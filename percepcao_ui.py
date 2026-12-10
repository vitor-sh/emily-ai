"""Percepção estruturada da tela para o agente visual.

Em vez de o modelo chutar uma célula da grade, a Emily descobre os elementos
reais da janela e numera cada um no print (set-of-marks), como no Agent S3 e
no OmniParser:

1. Árvore de acessibilidade (AT-SPI, ``pyatspi``): nome, papel e posição exata
   de botões, campos, abas, itens de lista e menus da janela ativa e do painel.
2. OCR (``tesseract``), só quando a acessibilidade entrega pouca coisa, como em
   jogos, apps Electron e páginas sem rótulo.
3. A grade 10x10 continua desenhada por baixo como último recurso.

Tudo aqui é opcional e falha em silêncio: sem pyatspi, sem tesseract ou sem
Pillow, o agente funciona exatamente como antes, só com a grade.
"""

from __future__ import annotations

import base64
import os
import re
import shutil
import subprocess
import tempfile
import time
import unicodedata
from dataclasses import asdict, dataclass, field
from io import BytesIO
from typing import Any, Optional

MAX_ELEMENTOS = max(10, int(os.getenv("EMILY_AGENTE_UI_MAX_ELEMENTOS", "70")))
MAX_NOS_ATSPI = 3000
TEMPO_MAX_ATSPI = 1.5
MIN_ELEMENTOS_SEM_OCR = 4


@dataclass
class ElementoUI:
    numero: int
    papel: str
    nome: str
    x: int  # coordenadas lógicas da área de trabalho (as mesmas do backend)
    y: int
    largura: int
    altura: int
    fonte: str = "acessibilidade"  # acessibilidade | ocr
    # Posição comprovada: Qt/KDE reportam coordenadas globais no Wayland. Em
    # toolkits que só sabem a posição relativa à janela o clique ainda passa
    # pela conferência visual.
    posicao_confiavel: bool = True
    # Só o UI Automation preenche os campos abaixo.
    estados: list[str] = field(default_factory=list)  # focado, marcado, expandido...
    valor: str = ""
    acoes: list[str] = field(default_factory=list)  # invocar, alternar, selecionar, expandir, valor
    janela: int = 0  # janela de primeiro nível de onde o elemento foi lido
    nativo: Any = field(default=None, repr=False, compare=False)  # IUIAutomationElement

    @property
    def centro(self) -> tuple[int, int]:
        return self.x + self.largura // 2, self.y + self.altura // 2

    def como_dict(self) -> dict[str, Any]:
        # O objeto COM não é serializável nem interessa fora deste processo.
        dados = asdict(ElementoUI(**{**self.__dict__, "nativo": None}))
        dados.pop("nativo", None)
        return dados

    def rotulo(self) -> str:
        nome = self.nome.replace("\n", " ").strip()
        if len(nome) > 60:
            nome = nome[:57] + "..."
        origem = " (texto lido)" if self.fonte == "ocr" else ""
        estados = f" [{', '.join(self.estados)}]" if self.estados else ""
        valor = self.valor.replace("\n", " ").strip()
        if len(valor) > 60:
            valor = valor[:57] + "..."
        valor = f" valor=\"{valor}\"" if valor else ""
        return f"[{self.numero}] {self.papel} \"{nome}\"{origem}{estados}{valor}"


@dataclass
class ResultadoPercepcao:
    imagem: Any
    elementos: list[ElementoUI] = field(default_factory=list)
    fontes: list[str] = field(default_factory=list)
    duracao: float = 0.0

    def por_numero(self, numero: Any) -> Optional[ElementoUI]:
        try:
            numero = int(numero)
        except (TypeError, ValueError):
            return None
        return next((e for e in self.elementos if e.numero == numero), None)

    def texto(self) -> str:
        return "\n".join(e.rotulo() for e in self.elementos)


def normalizar(texto: Any) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "").lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


def localizar_por_nome(elementos: list[ElementoUI], alvo: Any) -> Optional[ElementoUI]:
    """Grounding local e sem modelo: nome igual ao alvo, e só se for único.

    Um "Salvar" ambíguo (dois botões com o mesmo nome) devolve None e deixa a
    decisão para o localizador visual.
    """
    chave = normalizar(alvo)
    if not chave:
        return None
    # "botão Salvar" e "o campo de busca" também devem bater pelo nome.
    for prefixo in ("o ", "a ", "botao ", "aba ", "item ", "campo ", "menu ", "link ", "icone "):
        if chave.startswith(prefixo) and len(chave) > len(prefixo) + 1:
            chave_sem = chave[len(prefixo):]
            break
    else:
        chave_sem = chave
    iguais = [e for e in elementos if normalizar(e.nome) in {chave, chave_sem}]
    if len(iguais) == 1:
        return iguais[0]
    return None


# ── AT-SPI ───────────────────────────────────────────────────────────

_PAPEIS = {
    "push button": "botão", "button": "botão", "toggle button": "botão alternável",
    "check box": "caixa de seleção", "radio button": "opção", "menu item": "item de menu",
    "menu": "menu", "check menu item": "item de menu", "radio menu item": "item de menu",
    "link": "link", "entry": "campo", "text": "campo de texto", "password text": "campo de senha",
    "page tab": "aba", "list item": "item", "combo box": "lista suspensa",
    "table cell": "célula", "tree item": "item", "slider": "controle deslizante",
    "spin button": "campo numérico", "icon": "ícone", "tool bar": "",
}
_PAPEIS_COM_TEXTO_OPCIONAL = {"campo", "campo de texto", "campo de senha", "lista suspensa"}


def _ligar_barramento_acessibilidade() -> None:
    """Liga o AT-SPI da sessão, como faz um leitor de tela. Idempotente."""
    if not shutil.which("busctl"):
        return
    try:
        subprocess.run(
            ["busctl", "--user", "set-property", "org.a11y.Bus", "/org/a11y/bus",
             "org.a11y.Status", "IsEnabled", "b", "true"],
            capture_output=True, timeout=3, check=False,
        )
    except Exception:  # noqa: BLE001 - sem D-Bus: segue sem acessibilidade
        pass


class LeitorAcessibilidade:
    """Lê os elementos visíveis da janela ativa e do painel do Plasma.

    No Windows, delega para o UI Automation (janela ativa + barra de tarefas).
    """

    def __init__(self) -> None:
        self._pyatspi = None
        self._uia: Optional["LeitorUIAutomation"] = None
        self._preparado = False

    def disponivel(self) -> bool:
        if not self._preparado:
            self._preparado = True
            if os.getenv("EMILY_AGENTE_UI_ACESSIBILIDADE", "1") == "0":
                return False
            if os.name == "nt":
                leitor = LeitorUIAutomation()
                self._uia = leitor if leitor.disponivel() else None
                return self._uia is not None
            try:
                import pyatspi  # type: ignore
                self._pyatspi = pyatspi
                _ligar_barramento_acessibilidade()
            except Exception:  # noqa: BLE001
                self._pyatspi = None
        return self._pyatspi is not None or self._uia is not None

    def ler(self, geometria: dict[str, int]) -> list[dict[str, Any]]:
        if not self.disponivel():
            return []
        if self._uia is not None:
            return self._uia.ler(geometria)
        atspi = self._pyatspi
        limite_tempo = time.monotonic() + TEMPO_MAX_ATSPI
        contador = [0]
        achados: list[dict[str, Any]] = []
        try:
            area_trabalho = atspi.Registry.getDesktop(0)
        except Exception:  # noqa: BLE001
            return []

        def percorrer(no, profundidade: int, confiavel: bool) -> None:
            if profundidade > 45 or contador[0] >= MAX_NOS_ATSPI or time.monotonic() > limite_tempo:
                return
            contador[0] += 1
            try:
                estado = no.getState()
                if profundidade > 1 and not (estado.contains(atspi.STATE_SHOWING)
                                             and estado.contains(atspi.STATE_VISIBLE)):
                    return
                papel = _PAPEIS.get(no.getRoleName())
                if papel:
                    caixa = no.queryComponent().getExtents(atspi.DESKTOP_COORDS)
                    nome = str(no.name or "").strip()
                    if not nome and papel in _PAPEIS_COM_TEXTO_OPCIONAL:
                        nome = str(getattr(no, "description", "") or "").strip() or "(vazio)"
                    if nome and caixa.width > 2 and caixa.height > 2:
                        achados.append({
                            "papel": papel, "nome": nome, "x": int(caixa.x), "y": int(caixa.y),
                            "largura": int(caixa.width), "altura": int(caixa.height),
                            "posicao_confiavel": confiavel,
                            "habilitado": estado.contains(atspi.STATE_SENSITIVE),
                        })
                for indice in range(min(no.childCount, 400)):
                    filho = no.getChildAtIndex(indice)
                    if filho is not None:
                        percorrer(filho, profundidade + 1, confiavel)
            except Exception:  # noqa: BLE001 - nó sumiu no meio da leitura
                return

        for indice in range(area_trabalho.childCount):
            try:
                app = area_trabalho.getChildAtIndex(indice)
                if app is None or not app.childCount:
                    continue
                nome_app = str(app.name or "").lower()
                kit = str(getattr(app, "toolkitName", "") or "").lower()
                if nome_app == "plasmashell":
                    # Painel, lançador e bandeja: sempre por cima das janelas.
                    percorrer(app, 0, True)
                    continue
                for j in range(app.childCount):
                    janela = app.getChildAtIndex(j)
                    if janela is None or not janela.getState().contains(atspi.STATE_ACTIVE):
                        continue
                    # Só a janela ATIVA: janelas atrás dela também respondem ao
                    # AT-SPI e marcá-las faria o agente clicar no que não se vê.
                    caixa = janela.queryComponent().getExtents(atspi.DESKTOP_COORDS)
                    relativa = janela.queryComponent().getExtents(atspi.WINDOW_COORDS)
                    confiavel = "qt" in kit or (caixa.x, caixa.y) != (relativa.x, relativa.y) \
                        or (caixa.x, caixa.y) == (int(geometria.get("left", 0)), int(geometria.get("top", 0)))
                    percorrer(janela, 0, bool(confiavel))
            except Exception:  # noqa: BLE001
                continue
        return achados


# ── UI Automation (Windows) ──────────────────────────────────────────

# ControlType do UIA -> papel em português (mesmos rótulos do AT-SPI).
_PAPEIS_UIA = {
    50000: "botão", 50031: "botão", 50002: "caixa de seleção", 50003: "lista suspensa",
    50004: "campo", 50005: "link", 50007: "item", 50009: "menu", 50011: "item de menu",
    50013: "opção", 50015: "controle deslizante", 50016: "campo numérico", 50019: "aba",
    50024: "item", 50029: "célula",
}
_UIA_RETANGULO, _UIA_TIPO, _UIA_NOME = 30001, 30003, 30005
_UIA_HABILITADO, _UIA_AJUDA, _UIA_SENHA, _UIA_FORA_DA_TELA = 30010, 30013, 30019, 30022
_UIA_DESCENDENTES = 4
# Estado e padrões de controle, também vindos do cache (uma ida só ao app).
_UIA_FOCO = 30008
_UIA_TEM_INVOCAR, _UIA_TEM_ALTERNAR, _UIA_TEM_SELECIONAR = 30031, 30041, 30036
_UIA_TEM_EXPANDIR, _UIA_TEM_VALOR = 30028, 30043
_UIA_VALOR, _UIA_VALOR_SO_LEITURA = 30045, 30046
_UIA_ESTADO_ALTERNAR, _UIA_SELECIONADO, _UIA_ESTADO_EXPANDIR = 30086, 30079, 30070
_PROPRIEDADES_EXTRAS = (
    _UIA_FOCO, _UIA_TEM_INVOCAR, _UIA_TEM_ALTERNAR, _UIA_TEM_SELECIONAR, _UIA_TEM_EXPANDIR,
    _UIA_TEM_VALOR, _UIA_VALOR, _UIA_VALOR_SO_LEITURA, _UIA_ESTADO_ALTERNAR,
    _UIA_SELECIONADO, _UIA_ESTADO_EXPANDIR,
)
_PADRAO_INVOCAR, _PADRAO_SELECIONAR, _PADRAO_EXPANDIR = 10000, 10010, 10005
_PADRAO_VALOR, _PADRAO_ALTERNAR = 10002, 10015
_INTERFACES_PADRAO = {
    _PADRAO_INVOCAR: "IUIAutomationInvokePattern",
    _PADRAO_SELECIONAR: "IUIAutomationSelectionItemPattern",
    _PADRAO_EXPANDIR: "IUIAutomationExpandCollapsePattern",
    _PADRAO_VALOR: "IUIAutomationValuePattern",
    _PADRAO_ALTERNAR: "IUIAutomationTogglePattern",
}
_MODULO_UIA: Any = None  # módulo comtypes do UIAutomationCore, para QueryInterface
MAX_VALOR = 200


def _cache(el: Any, propriedade: int, padrao: Any = None) -> Any:
    try:
        return el.GetCachedPropertyValue(propriedade)
    except Exception:  # noqa: BLE001 - elemento falso ou propriedade fora do cache
        return padrao


def detalhes_uia(el: Any, senha: bool = False) -> dict[str, Any]:
    """Estados, valor e ações aceitas de um elemento, lidos do cache do UIA."""
    estados: list[str] = []
    acoes: list[str] = []
    if _cache(el, _UIA_FOCO) is True:
        estados.append("focado")
    if _cache(el, _UIA_TEM_INVOCAR) is True:
        acoes.append("invocar")
    if _cache(el, _UIA_TEM_ALTERNAR) is True:
        acoes.append("alternar")
        if _cache(el, _UIA_ESTADO_ALTERNAR) == 1:
            estados.append("marcado")
        elif _cache(el, _UIA_ESTADO_ALTERNAR) == 2:
            estados.append("indeterminado")
    if _cache(el, _UIA_TEM_SELECIONAR) is True:
        acoes.append("selecionar")
        if _cache(el, _UIA_SELECIONADO) is True:
            estados.append("selecionado")
    if _cache(el, _UIA_TEM_EXPANDIR) is True:
        acoes.append("expandir")
        expandir = _cache(el, _UIA_ESTADO_EXPANDIR)
        if expandir == 0:
            estados.append("recolhido")
        elif expandir in (1, 2):
            estados.append("expandido")
    valor = ""
    if _cache(el, _UIA_TEM_VALOR) is True:
        if _cache(el, _UIA_VALOR_SO_LEITURA) is not True:
            acoes.append("valor")
        # Senha nunca vai para o modelo nem para o log.
        valor = "" if senha else str(_cache(el, _UIA_VALOR, "") or "")[:MAX_VALOR]
    return {"estados": estados, "acoes": acoes, "valor": valor}


def elemento_uia_para_bruto(tipo: Any, nome: Any, retangulo: Any, habilitado: bool = True,
                            fora_da_tela: bool = False, senha: bool = False,
                            ajuda: Any = "") -> Optional[dict[str, Any]]:
    """Converte as propriedades de um elemento UIA no formato do AT-SPI.

    ``retangulo`` vem como (esquerda, topo, direita, base), em pixels físicos.
    """
    papel = _PAPEIS_UIA.get(int(tipo or 0))
    if not papel or fora_da_tela:
        return None
    if papel == "campo" and senha:
        papel = "campo de senha"
    try:
        esquerda, topo, direita, base = (int(v) for v in retangulo)
    except Exception:  # noqa: BLE001
        return None
    largura, altura = direita - esquerda, base - topo
    texto = str(nome or "").strip()
    if not texto and papel in _PAPEIS_COM_TEXTO_OPCIONAL:
        texto = str(ajuda or "").strip() or "(vazio)"
    if not texto or largura <= 2 or altura <= 2:
        return None
    return {
        "papel": papel, "nome": texto, "x": esquerda, "y": topo,
        "largura": largura, "altura": altura,
        "posicao_confiavel": True, "habilitado": bool(habilitado),
    }


class LeitorUIAutomation:
    """Lê botões, campos, abas e itens da janela em primeiro plano via UI Automation.

    Usa uma só chamada ``FindAllBuildCache`` por janela, filtrada pelos tipos de
    controle que interessam, para não atravessar a árvore elemento por elemento.
    """

    def __init__(self) -> None:
        self._uia = None
        self._condicao = None
        self._cache = None
        self._preparado = False

    def disponivel(self) -> bool:
        if not self._preparado:
            self._preparado = True
            if os.name != "nt":
                return False
            try:
                import comtypes  # type: ignore
                import comtypes.client  # type: ignore
                comtypes.CoInitialize()
                modulo = comtypes.client.GetModule("UIAutomationCore.dll")
                uia = comtypes.client.CreateObject(modulo.CUIAutomation, interface=modulo.IUIAutomation)
                condicoes = [uia.CreatePropertyCondition(_UIA_TIPO, t) for t in _PAPEIS_UIA]
                condicao = condicoes[0]
                for outra in condicoes[1:]:
                    condicao = uia.CreateOrCondition(condicao, outra)
                cache = uia.CreateCacheRequest()
                for prop in (_UIA_RETANGULO, _UIA_TIPO, _UIA_NOME, _UIA_HABILITADO,
                             _UIA_AJUDA, _UIA_SENHA, _UIA_FORA_DA_TELA, *_PROPRIEDADES_EXTRAS):
                    cache.AddProperty(prop)
                global _MODULO_UIA
                _MODULO_UIA = modulo
                self._uia, self._condicao, self._cache = uia, condicao, cache
            except Exception:  # noqa: BLE001 - sem comtypes/UIA: segue só com OCR
                self._uia = None
        return self._uia is not None

    @staticmethod
    def _janelas() -> list[int]:
        import ctypes
        user32 = ctypes.windll.user32
        janelas: list[int] = []
        ativa = user32.GetForegroundWindow()
        if ativa:
            janelas.append(int(ativa))
        # Barra de tarefas: sempre por cima, como o painel do Plasma no Linux.
        for classe in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            hwnd = user32.FindWindowW(classe, None)
            if hwnd and int(hwnd) not in janelas:
                janelas.append(int(hwnd))
        return janelas

    def ler(self, geometria: dict[str, int]) -> list[dict[str, Any]]:
        if not self.disponivel():
            return []
        achados: list[dict[str, Any]] = []
        limite_tempo = time.monotonic() + TEMPO_MAX_ATSPI
        for hwnd in self._janelas():
            if time.monotonic() > limite_tempo or len(achados) >= MAX_NOS_ATSPI:
                break
            try:
                raiz = self._uia.ElementFromHandle(hwnd)
                elementos = raiz.FindAllBuildCache(_UIA_DESCENDENTES, self._condicao, self._cache)
                total = min(int(elementos.Length), MAX_NOS_ATSPI)
            except Exception:  # noqa: BLE001 - janela fechou no meio
                continue
            for indice in range(total):
                try:
                    el = elementos.GetElement(indice)
                    r = el.CachedBoundingRectangle
                    senha = bool(el.CachedIsPassword)
                    bruto = elemento_uia_para_bruto(
                        el.CachedControlType, el.CachedName, (r.left, r.top, r.right, r.bottom),
                        habilitado=bool(el.CachedIsEnabled),
                        fora_da_tela=bool(el.CachedIsOffscreen),
                        senha=senha, ajuda=el.CachedHelpText,
                    )
                    if bruto:
                        bruto.update(detalhes_uia(el, senha=senha))
                        bruto["janela"] = int(hwnd)
                        bruto["nativo"] = el
                except Exception:  # noqa: BLE001
                    continue
                if bruto:
                    achados.append(bruto)
        return achados


# ── ação direta pelo UI Automation ───────────────────────────────────

class ElementoVencido(Exception):
    """O elemento da última leitura sumiu, mudou de lugar ou ficou desabilitado.

    Não há plano B por coordenada: a captura está velha e o agente deve olhar de
    novo antes de agir.
    """


TOLERANCIA_MOVIMENTO = 6  # px que um elemento pode andar sem ser considerado outro


def conferir_elemento(elemento: ElementoUI) -> None:
    """Confere, no app, se o elemento lido ainda está igual. Levanta ElementoVencido."""
    nativo = elemento.nativo
    if nativo is None:
        raise ElementoVencido("este elemento não veio do UI Automation")
    try:
        r = nativo.CurrentBoundingRectangle
        habilitado = bool(nativo.CurrentIsEnabled)
        fora = bool(nativo.CurrentIsOffscreen)
    except Exception as exc:  # noqa: BLE001 - COMError: o elemento não existe mais
        raise ElementoVencido(f"o elemento [{elemento.numero}] não existe mais") from exc
    if fora or (r.right - r.left) <= 2 or (r.bottom - r.top) <= 2:
        raise ElementoVencido(f"o elemento [{elemento.numero}] saiu da tela")
    if not habilitado:
        raise ElementoVencido(f"o elemento [{elemento.numero}] ficou desabilitado")
    if (abs(r.left - elemento.x) > TOLERANCIA_MOVIMENTO
            or abs(r.top - elemento.y) > TOLERANCIA_MOVIMENTO
            or abs((r.right - r.left) - elemento.largura) > TOLERANCIA_MOVIMENTO
            or abs((r.bottom - r.top) - elemento.altura) > TOLERANCIA_MOVIMENTO):
        raise ElementoVencido(f"o elemento [{elemento.numero}] mudou de lugar desde a captura")


def _padrao(nativo: Any, padrao_id: int) -> Any:
    """Padrão de controle já convertido para a interface certa, ou None."""
    try:
        bruto = nativo.GetCurrentPattern(padrao_id)
    except Exception:  # noqa: BLE001
        return None
    if not bruto:
        return None
    nome = _INTERFACES_PADRAO.get(padrao_id)
    interface = getattr(_MODULO_UIA, nome, None) if _MODULO_UIA is not None and nome else None
    if interface is None:
        return bruto
    try:
        return bruto.QueryInterface(interface)
    except Exception:  # noqa: BLE001
        return None


TEMPO_MAX_PADRAO = 3.0


def _chamar_com_limite(funcao: Any, *args: Any) -> bool:
    """Roda a chamada do padrão numa thread própria. False se passou do limite.

    Em apps Win32, Invoke num botão que abre um diálogo modal só retorna quando o
    diálogo fecha. Sem o limite, o agente travaria esperando. Os objetos do UIA
    são ágeis, então podem ser usados de outra thread.
    """
    import threading

    erro: list[BaseException] = []

    def alvo() -> None:
        try:
            import comtypes  # type: ignore
            comtypes.CoInitialize()
        except Exception:  # noqa: BLE001 - fora do Windows (testes)
            comtypes = None  # type: ignore
        try:
            funcao(*args)
        except BaseException as exc:  # noqa: BLE001
            erro.append(exc)
        finally:
            if comtypes is not None:
                try:
                    comtypes.CoUninitialize()
                except Exception:  # noqa: BLE001
                    pass

    linha = threading.Thread(target=alvo, name="emily-uia-padrao", daemon=True)
    linha.start()
    linha.join(TEMPO_MAX_PADRAO)
    if linha.is_alive():
        return False
    if erro:
        raise erro[0]
    return True


def _meio(nome: str, respondeu: bool) -> str:
    return nome if respondeu else f"{nome}; o app não respondeu em {TEMPO_MAX_PADRAO:.0f} s, talvez tenha aberto um diálogo"


def acionar_elemento(elemento: ElementoUI) -> str:
    """Clique semântico: aciona o controle pelo padrão do UIA, sem mover o mouse.

    Ordem: invocar > alternar > selecionar > expandir/recolher. Devolve o nome do
    meio usado, ou "" se o elemento não aceita nenhum (o chamador clica com o
    mouse). Levanta ElementoVencido se a captura está velha.
    """
    conferir_elemento(elemento)
    nativo = elemento.nativo
    if "invocar" in elemento.acoes:
        padrao = _padrao(nativo, _PADRAO_INVOCAR)
        if padrao is not None:
            return _meio("invocar", _chamar_com_limite(padrao.Invoke))
    if "alternar" in elemento.acoes:
        padrao = _padrao(nativo, _PADRAO_ALTERNAR)
        if padrao is not None:
            return _meio("alternar", _chamar_com_limite(padrao.Toggle))
    if "selecionar" in elemento.acoes:
        padrao = _padrao(nativo, _PADRAO_SELECIONAR)
        if padrao is not None:
            return _meio("selecionar", _chamar_com_limite(padrao.Select))
    if "expandir" in elemento.acoes:
        padrao = _padrao(nativo, _PADRAO_EXPANDIR)
        if padrao is not None:
            if "expandido" in elemento.estados:
                return _meio("recolher", _chamar_com_limite(padrao.Collapse))
            return _meio("expandir", _chamar_com_limite(padrao.Expand))
    return ""


def definir_valor_elemento(elemento: ElementoUI, texto: str) -> bool:
    """Troca o valor de um campo pelo ValuePattern. False se o campo não aceita."""
    conferir_elemento(elemento)
    if "valor" not in elemento.acoes:
        return False
    padrao = _padrao(elemento.nativo, _PADRAO_VALOR)
    if padrao is None:
        return False
    _chamar_com_limite(padrao.SetValue, str(texto))
    return True


# ── OCR ──────────────────────────────────────────────────────────────

_ROTULO_GRADE = re.compile(r"^[A-J][0-9]$")


def ler_texto_ocr(png: bytes, escala_x: float, escala_y: float,
                  esquerda: int, topo: int) -> list[dict[str, Any]]:
    """Linhas de texto via tesseract (se instalado), em coordenadas da área de trabalho."""
    binario = shutil.which("tesseract")
    if not binario or os.getenv("EMILY_AGENTE_UI_OCR", "1") == "0":
        return []
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as arquivo:
        arquivo.write(png)
        caminho = arquivo.name
    try:
        saida = subprocess.run(
            [binario, caminho, "stdout", "-l", os.getenv("EMILY_AGENTE_UI_OCR_IDIOMAS", "por+eng"), "tsv"],
            capture_output=True, text=True, timeout=8, check=False,
        ).stdout
    except Exception:  # noqa: BLE001
        return []
    finally:
        try:
            os.unlink(caminho)
        except OSError:
            pass
    return agrupar_linhas_ocr(saida, escala_x, escala_y, esquerda, topo)


def agrupar_linhas_ocr(tsv: str, escala_x: float, escala_y: float,
                       esquerda: int, topo: int) -> list[dict[str, Any]]:
    linhas: dict[tuple, list[tuple[str, int, int, int, int]]] = {}
    for linha in (tsv or "").splitlines()[1:]:
        partes = linha.split("\t")
        if len(partes) < 12:
            continue
        try:
            confianca = float(partes[10])
            x, y, w, h = (int(v) for v in partes[6:10])
        except ValueError:
            continue
        palavra = partes[11].strip()
        if confianca < 60 or not palavra or _ROTULO_GRADE.match(palavra):
            continue
        linhas.setdefault(tuple(partes[1:5]), []).append((palavra, x, y, w, h))
    resultado = []
    for palavras in linhas.values():
        x0 = min(p[1] for p in palavras)
        y0 = min(p[2] for p in palavras)
        x1 = max(p[1] + p[3] for p in palavras)
        y1 = max(p[2] + p[4] for p in palavras)
        texto = " ".join(p[0] for p in palavras)
        if len(normalizar(texto)) < 2:
            continue
        resultado.append({
            "papel": "texto", "nome": texto,
            "x": esquerda + int(x0 * escala_x), "y": topo + int(y0 * escala_y),
            "largura": max(3, int((x1 - x0) * escala_x)), "altura": max(3, int((y1 - y0) * escala_y)),
            "fonte": "ocr", "posicao_confiavel": False,
        })
    return resultado


# ── marcas numeradas ─────────────────────────────────────────────────

def _filtrar(brutos: list[dict[str, Any]], geometria: dict[str, int]) -> list[dict[str, Any]]:
    esquerda, topo = int(geometria.get("left", 0)), int(geometria.get("top", 0))
    direita, base = esquerda + int(geometria["width"]), topo + int(geometria["height"])
    vistos: set[tuple[int, int, int, int]] = set()
    filtrados = []
    for item in brutos:
        if item.get("habilitado") is False:
            continue
        cx, cy = item["x"] + item["largura"] // 2, item["y"] + item["altura"] // 2
        if not (esquerda <= cx < direita and topo <= cy < base):
            continue
        # Elementos gigantes (a área inteira de uma lista) não ajudam a apontar.
        if item["largura"] * item["altura"] > 0.35 * geometria["width"] * geometria["height"]:
            continue
        chave = (item["x"] // 4, item["y"] // 4, item["largura"] // 4, item["altura"] // 4)
        if chave in vistos:
            continue
        vistos.add(chave)
        filtrados.append(item)
    # Ordem de leitura: de cima pra baixo, da esquerda pra direita.
    filtrados.sort(key=lambda e: (e["y"] // 12, e["x"]))
    return filtrados[:MAX_ELEMENTOS]


def desenhar_marcas(imagem_b64: str, elementos: list[ElementoUI],
                    geometria: dict[str, int]) -> str:
    """Caixa fina e etiqueta numerada em cada elemento, sobre a captura com grade."""
    from PIL import Image, ImageDraw, ImageFont

    figura = Image.open(BytesIO(base64.b64decode(imagem_b64))).convert("RGB")
    desenho = ImageDraw.Draw(figura, "RGBA")
    escala_x = figura.width / max(1, int(geometria["width"]))
    escala_y = figura.height / max(1, int(geometria["height"]))
    try:
        fonte = ImageFont.load_default(size=12)
    except TypeError:  # Pillow antigo
        fonte = ImageFont.load_default()
    for elemento in elementos:
        x0 = (elemento.x - int(geometria.get("left", 0))) * escala_x
        y0 = (elemento.y - int(geometria.get("top", 0))) * escala_y
        x1, y1 = x0 + elemento.largura * escala_x, y0 + elemento.altura * escala_y
        cor = (0, 200, 255, 255) if elemento.fonte == "acessibilidade" else (255, 170, 0, 255)
        desenho.rectangle((x0, y0, x1, y1), outline=cor, width=1)
        rotulo = str(elemento.numero)
        caixa = desenho.textbbox((0, 0), rotulo, font=fonte)
        largura, altura = caixa[2] - caixa[0] + 4, caixa[3] - caixa[1] + 3
        # Etiqueta no canto superior esquerdo, por fora quando há espaço, para
        # não esconder o texto do próprio elemento.
        ex, ey = max(0, x0), y0 - altura if y0 - altura >= 0 else y0
        desenho.rectangle((ex, ey, ex + largura, ey + altura), fill=(0, 0, 0, 215))
        desenho.text((ex + 2, ey + 1), rotulo, fill=cor, font=fonte)
    saida = BytesIO()
    figura.save(saida, format="PNG", compress_level=6)
    return base64.b64encode(saida.getvalue()).decode("ascii")


def miniatura_passo(imagem_b64: Any, geometria: dict[str, int],
                    alvo: Optional[tuple[int, int, int, int]] = None,
                    largura_max: int = 360) -> str:
    """JPEG pequeno do passo para o painel, com o alvo destacado. Vazio se falhar."""
    try:
        from PIL import Image, ImageDraw

        figura = Image.open(BytesIO(base64.b64decode(str(imagem_b64)))).convert("RGB")
        if alvo:
            desenho = ImageDraw.Draw(figura)
            ex = figura.width / max(1, int(geometria["width"]))
            ey = figura.height / max(1, int(geometria["height"]))
            x, y, w, h = alvo
            x0 = (x - int(geometria.get("left", 0))) * ex
            y0 = (y - int(geometria.get("top", 0))) * ey
            raio = max(6, int(10 * figura.width / largura_max))
            x1, y1 = x0 + max(w * ex, 1), y0 + max(h * ey, 1)
            if w <= 1 and h <= 1:
                x0, y0, x1, y1 = x0 - raio, y0 - raio, x0 + raio, y0 + raio
            for borda, cor in ((7, (0, 0, 0)), (4, (255, 0, 255))):
                desenho.rectangle((x0 - 3, y0 - 3, x1 + 3, y1 + 3), outline=cor, width=borda)
        figura.thumbnail((largura_max, largura_max), Image.Resampling.LANCZOS)
        saida = BytesIO()
        figura.save(saida, format="JPEG", quality=70)
        return base64.b64encode(saida.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001 - captura falsa de teste ou formato inesperado
        return ""


class PercepcaoUI:
    """Junta acessibilidade, OCR e marcas numeradas em uma captura."""

    def __init__(self, leitor: Optional[LeitorAcessibilidade] = None, usar_ocr: bool = True) -> None:
        self.leitor = leitor or LeitorAcessibilidade()
        self.usar_ocr = usar_ocr

    def perceber(self, imagem_b64: Any, geometria: dict[str, int]) -> ResultadoPercepcao:
        inicio = time.monotonic()
        if not isinstance(imagem_b64, str) or not geometria.get("width"):
            return ResultadoPercepcao(imagem_b64)
        fontes = []
        brutos = self.leitor.ler(geometria)
        if brutos:
            fontes.append("acessibilidade")
        dentro = _filtrar(brutos, geometria)
        if self.usar_ocr and len([e for e in dentro if e.get("papel") != "item"]) < MIN_ELEMENTOS_SEM_OCR:
            try:
                png = base64.b64decode(imagem_b64)
                from PIL import Image
                figura = Image.open(BytesIO(png))
                ocr = ler_texto_ocr(
                    png, int(geometria["width"]) / figura.width, int(geometria["height"]) / figura.height,
                    int(geometria.get("left", 0)), int(geometria.get("top", 0)),
                )
            except Exception:  # noqa: BLE001
                ocr = []
            if ocr:
                fontes.append("ocr")
                dentro = _filtrar(brutos + ocr, geometria)
        elementos = [
            ElementoUI(numero=i, papel=e["papel"], nome=e["nome"], x=e["x"], y=e["y"],
                       largura=e["largura"], altura=e["altura"], fonte=e.get("fonte", "acessibilidade"),
                       posicao_confiavel=bool(e.get("posicao_confiavel", True)),
                       estados=list(e.get("estados") or []), valor=str(e.get("valor") or ""),
                       acoes=list(e.get("acoes") or []), janela=int(e.get("janela") or 0),
                       nativo=e.get("nativo"))
            for i, e in enumerate(dentro, start=1)
        ]
        imagem = imagem_b64
        if elementos:
            try:
                imagem = desenhar_marcas(imagem_b64, elementos, geometria)
            except Exception as exc:  # noqa: BLE001
                print(f"[AGENTE_UI] não consegui desenhar as marcas: {exc}")
                elementos = []
        return ResultadoPercepcao(imagem, elementos, fontes, time.monotonic() - inicio)
