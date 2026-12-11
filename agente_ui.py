"""Agente visual contínuo, seguro, testável e multiplataforma da Emily.

O estado mutável vive em :class:`SessaoAgenteUI`. As funções no fim do arquivo
preservam o contrato legado usado por ``main.py``, ``automacao.py`` e
``ferramentas.py``.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import unicodedata
from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional
from cursor_agente import CursorAgente

from desktop_backend import (
    BackendDesktop,
    ErroBackendDesktop,
    navegador_padrao_linux,
    selecionar_backend_desktop,
)
from percepcao_ui import (
    ElementoVencido,
    PercepcaoUI,
    ResultadoPercepcao,
    acionar_elemento,
    definir_valor_elemento,
    localizar_por_nome,
    miniatura_passo,
)


IMG_W = 1280
IMG_H = 720
MAX_PASSOS = max(1, int(os.getenv("EMILY_AGENTE_UI_MAX_PASSOS", "100")))
MAX_PASSOS_SEM_DECISAO = max(1, int(os.getenv("EMILY_AGENTE_UI_MAX_SEM_DECISAO", "3")))
TIMEOUT_SESSAO = max(5.0, float(os.getenv("EMILY_AGENTE_UI_TIMEOUT", "900")))
TIMEOUT_SEM_PROGRESSO = max(5.0, float(os.getenv("EMILY_AGENTE_UI_TIMEOUT_PROGRESSO", "180")))
INTERVALO_PASSOS = max(0.0, float(os.getenv("EMILY_AGENTE_UI_INTERVALO", "1.5")))
TIMEOUT_CONFIRMACAO_DESTRUTIVA = max(
    5.0, float(os.getenv("EMILY_AGENTE_UI_TIMEOUT_CONFIRMACAO", "120"))
)
# Vigia: o agente dorme e compara capturas localmente (sem modelo) até a tela mudar.
VIGIA_INTERVALO_MIN = 3.0
VIGIA_INTERVALO_MAX = 600.0
VIGIA_ESPERA_MAX = 3600.0
VIGIA_TOTAL_MAX = max(60.0, float(os.getenv("EMILY_AGENTE_UI_VIGIA_MAX", str(12 * 3600))))
VIGIA_FRACAO_MUDANCA = max(0.0005, float(os.getenv("EMILY_AGENTE_UI_VIGIA_SENSIBILIDADE", "0.005")))
VIGIA_RUIDO_MAX = 0.015  # acima disso na primeira olhada já é mudança de verdade (ruído medido: <0,5%)
MAX_HISTORICO = 20
MAX_CONTEXTOS = 5
MAX_TROCAS_JANELA = max(1, int(os.getenv("EMILY_AGENTE_UI_MAX_TROCAS_JANELA", "2")))
# Painel: quantos passos ficam listados e quantos guardam a miniatura do print.
MAX_PASSOS_PAINEL = 30
MINIATURAS_PAINEL = 4
# Memória visual: capturas reduzidas dos passos anteriores enviadas ao modelo.
MEMORIA_VISUAL = max(0, min(3, int(os.getenv("EMILY_AGENTE_UI_MEMORIA_VISUAL", "2"))))
# Ações que apontam algo na tela e podem usar elemento/alvo em vez de célula.
ACOES_COM_ALVO = {"clicar", "clicar_celula", "clicar_tarefa", "clicar_direito", "duplo_clique",
                  "mover_mouse", "digitar", "digitar_unicode", "rolar", "definir_valor"}
# Clique pelo UI Automation (Invoke/Toggle/Select/Expand) quando o elemento aceita;
# o mouse fica para o que não tem padrão de controle. "0" volta ao clique por posição.
ACAO_SEMANTICA = os.getenv("EMILY_AGENTE_UI_ACAO_SEMANTICA", "1") != "0"

ESTADOS_FINAIS = {"concluido", "erro", "cancelado", "limite", "watchdog"}

# Sequência: vários passos decididos sobre a MESMA captura, executados de uma vez,
# com uma captura nova só no fim. Ideia tirada do "agir em lote e depois observar"
# do agente do ChatGPT. Só entram ações locais e previsíveis; o que troca de
# janela, abre app, roda ferramenta ou apaga coisas continua um passo por vez.
MAX_PASSOS_SEQUENCIA = max(2, min(10, int(os.getenv("EMILY_AGENTE_UI_MAX_SEQUENCIA", "6"))))
ACOES_EM_SEQUENCIA = {"clicar", "clicar_celula", "duplo_clique", "clicar_direito", "digitar",
                      "digitar_unicode", "definir_valor", "pressionar", "apagar_tudo", "atalho",
                      "rolar", "mover_mouse", "esperar"}
PAUSA_ENTRE_PASSOS_SEQUENCIA = 0.12


@dataclass
class EstadoAgenteUI:
    estado: str = "parado"
    objetivo: str = ""
    action_id: str = ""  # vazio: tarefa iniciada no desktop
    passo: int = 0
    max_passos: int = MAX_PASSOS
    mensagem: str = ""
    ultima_acao: str = ""
    erro: str = ""
    iniciado_em: Optional[float] = None
    atualizado_em: float = field(default_factory=time.time)
    finalizado_em: Optional[float] = None
    backend: dict[str, Any] = field(default_factory=dict)
    historico: list[str] = field(default_factory=list)
    tempos: dict[str, dict[str, float]] = field(default_factory=dict)
    modo_vigia: bool = False  # a tarefa usa vigia: pode durar horas, sem ser "travada"
    # Painel: cada passo executado com descrição, pensamento, reflexão, alvo e miniatura.
    passos: list[dict[str, Any]] = field(default_factory=list)
    pensamento: str = ""
    percepcao: dict[str, Any] = field(default_factory=dict)

    @property
    def ativo(self) -> bool:
        return self.estado not in ({"parado"} | ESTADOS_FINAIS)

    def como_dict(self) -> dict[str, Any]:
        dados = asdict(self)
        dados["ativo"] = self.ativo
        return dados


DecisorUI = Callable[[Any, str, list[str], list[str], str], Optional[dict]]
VerificadorResultadoUI = Callable[[Any, str, list[str], Optional[Any]], Optional[dict]]
OuvinteEstado = Callable[[dict[str, Any]], None]


def _decisor_padrao(
    imagem: Any,
    objetivo: str,
    historico: list[str],
    contexto_telas: list[str],
    contexto_fixo: str,
    catalogo_ferramentas: Optional[list] = None,
    resultados_ferramentas: Optional[list] = None,
    elementos_texto: str = "",
    imagens_anteriores: Optional[list] = None,
) -> Optional[dict]:
    import modelo
    return modelo.decidir_proxima_acao_ui(
        imagem, objetivo, historico, contexto_telas,
        contexto_fixo=contexto_fixo,
        catalogo_ferramentas=catalogo_ferramentas,
        resultados_ferramentas=resultados_ferramentas,
        elementos_texto=elementos_texto,
        imagens_anteriores=imagens_anteriores,
    )


def _verificador_resultado_padrao(
    imagem_atual: Any, objetivo: str, historico: list[str], imagem_anterior: Optional[Any],
) -> Optional[dict]:
    import modelo
    return modelo.verificar_resultado_ui(imagem_atual, objetivo, historico, imagem_anterior)


def _localizador_padrao(imagem: Any, alvo: str, elementos_texto: str) -> Optional[dict]:
    """Grounding separado do planejamento, como o worker/ACI do Agent S."""
    import modelo
    return modelo.localizar_alvo_ui(imagem, alvo, elementos_texto)


def _miniatura_vigia(imagem: Any, area: Optional[tuple] = None) -> Any:
    """Captura reduzida em cinza para comparar telas sem modelo. Sem PIL, a própria captura."""
    try:
        import base64
        from io import BytesIO
        from PIL import Image
        bruto = base64.b64decode(imagem) if isinstance(imagem, str) else imagem
        figura = Image.open(BytesIO(bruto)).convert("L")
        if area:
            x0, y0, x1, y1 = area
            w, h = figura.size
            figura = figura.crop((int(x0 * w), int(y0 * h), max(int(x0 * w) + 1, int(x1 * w)),
                                  max(int(y0 * h) + 1, int(y1 * h))))
        return list(figura.resize((96, 54)).tobytes())
    except Exception:  # noqa: BLE001 - backend de teste ou formato inesperado
        return imagem


def _fracao_mudada(antes: Any, depois: Any, limiar: int = 24) -> float:
    """Fração de pixels que mudaram de forma visível (0 a 1)."""
    if not isinstance(antes, list) or not isinstance(depois, list) or len(antes) != len(depois):
        return 0.0 if antes == depois else 1.0
    mudados = sum(1 for a, b in zip(antes, depois) if abs(a - b) > limiar)
    return mudados / max(1, len(antes))


def _contexto_fixo_padrao() -> str:
    partes = []
    try:
        import modelo
        personalidade = (modelo.EMILY_PERSONALIDADE or "").strip()
        if personalidade:
            partes.append(
                "[IDENTIDADE E PERSONALIDADE DA EMILY — use apenas nas mensagens finais]\n"
                + personalidade
            )
    except Exception:
        pass
    try:
        import memoria
        memoria_txt = (memoria.formatar_para_prompt() or "").strip()
        if memoria_txt:
            partes.append("[CONTEXTO DO USUÁRIO]\n" + memoria_txt)
    except Exception:
        pass
    return "\n\n".join(partes)


class SessaoAgenteUI:
    """Uma execução do agente com estado, sincronização e dependências próprias."""

    def __init__(
        self,
        backend: Optional[BackendDesktop] = None,
        decisor: Optional[DecisorUI] = None,
        callback_falar: Optional[Callable[[str], None]] = None,
        callback_estado: Optional[OuvinteEstado] = None,
        max_passos: int = MAX_PASSOS,
        timeout_total: float = TIMEOUT_SESSAO,
        timeout_sem_progresso: float = TIMEOUT_SEM_PROGRESSO,
        intervalo_passos: float = INTERVALO_PASSOS,
        relogio: Callable[[], float] = time.monotonic,
        verificar_cliques: Optional[bool] = None,
        verificar_resultado: Optional[bool] = None,
        verificador_resultado: Optional[VerificadorResultadoUI] = None,
        timeout_confirmacao_destrutiva: float = TIMEOUT_CONFIRMACAO_DESTRUTIVA,
        renovar_limites: Optional[bool] = None,
        avisar_celular: Optional[Callable[[str, str], None]] = None,
        presenca: Optional[Callable[[], bool]] = None,
        percepcao: Optional[PercepcaoUI] = None,
        usar_percepcao: Optional[bool] = None,
        localizador: Optional[Callable[[Any, str, str], Optional[dict]]] = None,
    ) -> None:
        self.avisar_celular = avisar_celular
        self.presenca = presenca
        self.backend = backend or selecionar_backend_desktop()
        # No Windows, o cursor animado (janela transparente, fora das capturas)
        # substitui a troca do cursor do sistema. Se ele não puder abrir, a seta
        # laranja antiga continua valendo.
        no_windows_real = os.name == "nt" and type(self.backend).__name__ == "BackendPyAutoGUI"
        self._overlay = None
        self._posicao_cursor: Optional[tuple[int, int]] = None
        # Janela em que a Emily está trabalhando: vem para a frente antes de cada
        # captura, como no agente do ChatGPT (activate_window antes de agir).
        self._janela_alvo = 0
        self._titulo_alvo = ""
        # Mouse e teclado do Vitor: separados dos da Emily por ganchos de baixo nível.
        self._vigia_entrada = None
        self._entrada_vista = 0
        if no_windows_real and os.getenv("EMILY_AGENTE_UI_VIGIAR_ENTRADA", "1") != "0":
            from entrada_windows import VigiaEntrada
            self._vigia_entrada = VigiaEntrada(ao_esc=self._esc_fisico)
        if no_windows_real:
            from cursor_overlay_windows import CursorOverlayWindows
            if CursorOverlayWindows.disponivel():
                self._overlay = CursorOverlayWindows()
        self._cursor = CursorAgente(type(self.backend).__name__ == "BackendKDEWayland"
                                    or (no_windows_real and self._overlay is None))
        self.decisor = decisor or _decisor_padrao
        self.renovar_limites = (decisor is None and os.getenv("EMILY_AGENTE_UI_RENOVAR_LIMITES", "1") != "0") if renovar_limites is None else renovar_limites
        self.callback_falar = callback_falar
        self.max_passos = max(1, int(max_passos))
        self.timeout_total = max(0.01, float(timeout_total))
        self.timeout_sem_progresso = max(0.01, float(timeout_sem_progresso))
        self.intervalo_passos = max(0.0, float(intervalo_passos))
        self._relogio = relogio
        if verificar_cliques is None:
            verificar_cliques = os.getenv("EMILY_AGENTE_UI_VERIFICAR_CLIQUES", "1").strip() != "0"
        self.verificar_cliques = bool(verificar_cliques)
        # Testes/integrações com decisor injetado escolhem explicitamente a
        # auditoria; a sessão real sempre a usa.
        self.verificar_resultado = (decisor is None) if verificar_resultado is None else bool(verificar_resultado)
        self.verificador_resultado = verificador_resultado or _verificador_resultado_padrao
        self.timeout_confirmacao_destrutiva = max(0.01, float(timeout_confirmacao_destrutiva))

        self._lock = threading.RLock()
        self._cancelar = threading.Event()
        self._executar = threading.Event()
        self._executar.set()
        self._finalizou = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._mensagens: queue.Queue[str] = queue.Queue()
        self._confirmacao_destrutiva_evento = threading.Event()
        self._confirmacao_destrutiva_resposta: Optional[bool] = None
        self._confirmacao_destrutiva_descricao = ""
        self._pergunta_evento = threading.Event()
        self._pergunta_descricao = ""
        self._pergunta_resposta = ""
        self._dominios_ferramentas: set[str] = set()
        self._ferramentas_abertas: list[str] = []
        self._resultados_ferramentas: deque[str] = deque(maxlen=6)
        self._espera_inicio = 0.0
        self._espera_nivel = 0
        self._orcamento_tempo = self.timeout_total
        self._progresso_tempo = 0
        self._progresso_passos = 0
        self._falhas_operacionais = 0
        self._aguarda_progresso_visual = False
        self._destrutivas_negadas: set[str] = set()
        self._vigia_acumulada = 0.0
        self._ouvintes: list[OuvinteEstado] = []
        if callback_estado:
            self._ouvintes.append(callback_estado)

        self._historico: deque[str] = deque(maxlen=MAX_HISTORICO)
        self._contexto_telas: deque[str] = deque(maxlen=MAX_CONTEXTOS)
        self._assinatura_anterior = ""
        self._ultimo_tipo_assinatura = ""
        self._repeticoes = 0
        self._trocas_janela = 0
        self._apps_lancados: set[str] = set()
        self._foco_pendente = False
        self._inicio_mono = 0.0
        self._ultimo_progresso = 0.0
        self._contexto_fixo = ""
        self._imagem_antes_ultima_acao: Optional[Any] = None
        self._verificacoes_finais_recusadas = 0
        # Sessões com decisor injetado (testes) não leem a acessibilidade real.
        if usar_percepcao is None:
            usar_percepcao = decisor is None and os.getenv("EMILY_AGENTE_UI_PERCEPCAO", "1") != "0"
        self.percepcao = percepcao or (PercepcaoUI() if usar_percepcao else None)
        self.localizador = localizador or _localizador_padrao
        self._percepcao_atual: Optional[ResultadoPercepcao] = None
        self._memoria_visual: deque[str] = deque(maxlen=max(1, MEMORIA_VISUAL))
        self._sem_efeito_seguidos = 0
        self._imagem_passo: Optional[Any] = None
        self.estado = EstadoAgenteUI(max_passos=self.max_passos)

    # ── observabilidade ──────────────────────────────────────────

    def adicionar_ouvinte(self, callback: OuvinteEstado) -> None:
        if not callback:
            return
        with self._lock:
            if callback not in self._ouvintes:
                self._ouvintes.append(callback)

    def remover_ouvinte(self, callback: OuvinteEstado) -> None:
        with self._lock:
            if callback in self._ouvintes:
                self._ouvintes.remove(callback)

    def retrato(self, miniaturas: bool = True) -> dict[str, Any]:
        with self._lock:
            if not self.estado.backend:
                try:
                    self.estado.backend = self.backend.capacidades().como_dict()
                except Exception as exc:  # noqa: BLE001
                    self.estado.backend = {
                        "nome": type(self.backend).__name__,
                        "captura": False,
                        "entrada": False,
                        "janelas": False,
                        "motivo_indisponivel": str(exc),
                    }
            self.estado.historico = list(self._historico)
            dados = self.estado.como_dict()
            if not miniaturas:
                dados["passos"] = [
                    {k: v for k, v in p.items() if k != "miniatura"} for p in dados.get("passos", [])
                ]
            dados["tipo_pergunta"] = "duvida" if self._pergunta_descricao else "confirmacao" if self._confirmacao_destrutiva_descricao else ""
            return dados

    @contextmanager
    def _medir(self, fase: str):
        """Tempos agregados da sessão; não guarda imagens, comandos ou prompts.

        execução inclui verificações de clique; suas fases internas são detalhadas
        separadamente. Portanto os totais das fases não devem ser somados.
        """
        inicio = time.perf_counter()
        try:
            yield
        finally:
            duracao = time.perf_counter() - inicio
            with self._lock:
                dado = self.estado.tempos.setdefault(fase, {
                    "chamadas": 0, "total_s": 0.0, "ultima_s": 0.0,
                })
                dado["chamadas"] += 1
                dado["total_s"] += duracao
                dado["ultima_s"] = duracao

    def _pausa_apos_acao(self, decisao: dict, sucesso: bool) -> float:
        # Menos espera só para entrada local simples e ferramentas concluídas.
        # Enter/Tab/atalhos podem navegar, trocar foco ou iniciar carregamentos.
        # Nesses casos conservamos a pausa original, inclusive após falhas.
        if sucesso:
            tipo = str(decisao.get("acao") or "").strip().lower()
            if tipo in {"digitar", "digitar_unicode", "apagar_tudo", "definir_valor"}:
                return min(self.intervalo_passos, 0.15)
            if tipo == "ferramenta":
                # O catálogo já descreve o efeito, sem inferir pela frase humana.
                # Ferramentas de leitura não abrem/trocam janelas. Comandos livres
                # podem iniciar apps; conservar sua pausa é o lado seguro.
                import ferramentas
                ferramenta = ferramentas.CATALOGO.get(str(decisao.get("ferramenta") or decisao.get("nome") or ""))
                if ferramenta and ferramenta.somente_leitura:
                    return min(self.intervalo_passos, 0.15)
            if tipo == "pressionar" and str(decisao.get("texto") or "").lower() in {"backspace", "delete", "left", "right", "home", "end"}:
                return min(self.intervalo_passos, 0.15)
            if tipo == "esperar":
                return 0.0  # já esperou explicitamente; não duplicar a espera
        return self.intervalo_passos

    def _publicar(self) -> None:
        retrato = self.retrato()
        with self._lock:
            ouvintes = list(self._ouvintes)
        for callback in ouvintes:
            try:
                callback(retrato)
            except Exception as exc:  # noqa: BLE001
                print(f"[AGENTE_UI] ouvinte de estado falhou: {exc}")

    def _mudar_estado(self, estado: str, mensagem: str = "", erro: str = "") -> None:
        with self._lock:
            self.estado.estado = estado
            self.estado.mensagem = mensagem
            self.estado.erro = erro
            self.estado.atualizado_em = time.time()
            if estado in ESTADOS_FINAIS:
                self.estado.finalizado_em = self.estado.atualizado_em
            # Vigiando: o mouse volta a ser do Vitor enquanto o agente dorme.
            if estado in ESTADOS_FINAIS or estado in {"parado", "pausado", "cancelando", "aguardando_confirmacao", "vigiando"}:
                self._cursor.restaurar()
                if self._overlay is not None:
                    if estado in ESTADOS_FINAIS:
                        self._overlay.encerrar()
                    else:
                        self._overlay.esconder()
            elif not self._cancelar.is_set() and self._executar.is_set():
                self._cursor.ativar()
                if self._overlay is not None:
                    self._overlay.mostrar()
        self._publicar()

    def _registrar(self, texto: str, progresso: bool = False) -> None:
        texto = str(texto).strip()
        if not texto:
            return
        with self._lock:
            self._historico.append(texto)
            if progresso:
                self._ultimo_progresso = self._relogio()
                self._progresso_tempo += 1
                self._progresso_passos += 1

    def _presente(self) -> bool:
        if self.presenca is not None:
            return bool(self.presenca())
        if self.decisor is not _decisor_padrao:
            return True         # testes e integrações: comportamento de sempre (fala no PC)
        try:
            import presenca_pc
            return presenca_pc.ativo()
        except Exception:  # noqa: BLE001 - sem presença, o PC continua falando
            return True

    def _falar(self, texto: str, *, natural: bool = True) -> None:
        """Avisa o Vitor de um resultado, erro ou pergunta, onde ele estiver.

        No PC (teclado/mouse físico ou mídia nos últimos 5 min): fala aqui e, em vigia,
        o celular recebe só a notificação. Longe do PC: o celular notifica e fala, e o PC
        fica quieto. Tarefa iniciada pelo celular é avisada por lá (o acompanhamento).
        """
        if not texto:
            return
        if natural and self.decisor is _decisor_padrao:
            try:
                import modelo
                texto = modelo.aviso_natural(f"Tarefa: {self.estado.objetivo}\n{texto}",
                                             tipo="agente visual") or texto
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            do_celular = bool(self.estado.action_id)
            vigia = self.estado.modo_vigia
        presente = self._presente()
        if presente:
            if vigia and not do_celular:
                self._mandar_celular(texto, falar=False)
            if self.callback_falar:
                try:
                    self.callback_falar(texto)
                    return
                except Exception as exc:  # noqa: BLE001
                    print(f"[AGENTE_UI] callback de fala falhou: {exc}")
        elif not do_celular:
            self._mandar_celular(texto, falar=True)
        print(f"[AGENTE_UI] {texto}")

    def _mandar_celular(self, texto: str, *, falar: bool) -> None:
        if self.avisar_celular is not None:
            enviar = lambda: self.avisar_celular("Emily", texto[:900])  # noqa: E731
        else:
            def enviar():
                import presenca_pc
                presenca_pc.avisar_celular(texto, falar=falar)
        threading.Thread(target=enviar, name="emily-agente-ui-push", daemon=True).start()

    # ── ciclo de vida ────────────────────────────────────────────

    def iniciar(self, objetivo: str, em_thread: bool = True, action_id: str = "") -> bool:
        objetivo = (objetivo or "").strip()
        if not objetivo:
            raise ValueError("objetivo vazio")
        with self._lock:
            # Um callback pode pedir nova sessão ao receber o estado final,
            # antes de o finally anterior restaurar o cursor/fechar o backend.
            if self.estado.ativo or (self.estado.estado in ESTADOS_FINAIS and not self._finalizou.is_set()):
                return False
            capacidades = self.backend.capacidades()
            if not capacidades.captura or not capacidades.entrada:
                motivo = capacidades.motivo_indisponivel or "backend desktop incompleto"
                self.estado.backend = capacidades.como_dict()
                self._mudar_estado("erro", motivo, motivo)
                self._finalizou.set()
                return False
            self._cancelar.clear()
            self._executar.set()
            self._finalizou.clear()
            self._historico.clear()
            self._contexto_telas.clear()
            self._imagem_antes_ultima_acao = None
            self._verificacoes_finais_recusadas = 0
            self._confirmacao_destrutiva_evento.clear()
            self._confirmacao_destrutiva_resposta = None
            self._confirmacao_destrutiva_descricao = ""
            self._pergunta_evento.clear()
            self._pergunta_descricao = ""
            self._pergunta_resposta = ""
            self._dominios_ferramentas.clear()
            self._ferramentas_abertas.clear()
            self._resultados_ferramentas.clear()
            self._memoria_visual.clear()
            self._percepcao_atual = None
            self._sem_efeito_seguidos = 0
            self._imagem_passo = None
            self._espera_nivel = 0
            self._orcamento_tempo = self.timeout_total
            self._progresso_tempo = self._progresso_passos = 0
            self._falhas_operacionais = 0
            self._aguarda_progresso_visual = False
            self._destrutivas_negadas.clear()
            self._vigia_acumulada = 0.0
            while True:
                try:
                    self._mensagens.get_nowait()
                except queue.Empty:
                    break
            self._assinatura_anterior = ""
            self._ultimo_tipo_assinatura = ""
            self._repeticoes = 0
            self._trocas_janela = 0
            self._apps_lancados.clear()
            self._foco_pendente = False
            self._janela_alvo = 0
            self._titulo_alvo = ""
            self._inicio_mono = self._relogio()
            self._ultimo_progresso = self._inicio_mono
            self._contexto_fixo = _contexto_fixo_padrao()
            self.estado = EstadoAgenteUI(
                estado="iniciando",
                objetivo=objetivo,
                action_id=action_id,
                max_passos=self.max_passos,
                iniciado_em=time.time(),
                backend=capacidades.como_dict(),
            )
        self._publicar()
        if em_thread:
            self._thread = threading.Thread(
                target=self.executar,
                name="emily-agente-ui",
                daemon=True,
            )
            self._thread.start()
        else:
            self.executar()
        return True

    def executar(self) -> dict[str, Any]:
        if self._vigia_entrada is not None:
            self._vigia_entrada.iniciar()
            self._entrada_vista = self._vigia_entrada.contagem()
        try:
            self._mudar_estado("rodando", "Analisando a tela")
            for passo in self._passos():
                with self._lock:
                    self.estado.passo = passo
                motivo_watchdog = self._motivo_watchdog()
                if motivo_watchdog:
                    if not self._orientar_apos_limite(motivo_watchdog):
                        self._encerrar_watchdog(motivo_watchdog)
                        break
                if not self._aguardar_retomada():
                    self._encerrar_cancelada()
                    break
                self._consumir_mensagens()

                self._trazer_alvo_para_frente()
                self._mudar_estado("capturando", f"Capturando a tela ({passo}/{self.max_passos})")
                try:
                    with self._medir("captura"):
                        imagem = self.backend.capturar_tela_com_grade()
                except Exception as exc:  # noqa: BLE001
                    self._encerrar_erro(f"Não consegui capturar a tela: {exc}")
                    break
                if self._aguarda_progresso_visual:
                    if imagem != self._imagem_antes_ultima_acao:
                        self._registrar("PROGRESSO VISUAL: a captura mudou após a ação; conferir o conteúdo.", progresso=True)
                    self._aguarda_progresso_visual = False
                # A captura crua continua sendo a referência da vigia, do
                # progresso visual e da auditoria; só o modelo vê as marcas.
                if self._vigia_entrada is not None:
                    self._entrada_vista = self._vigia_entrada.contagem()
                imagem_modelo = self._perceber(imagem)
                if self._cancelar.is_set():
                    self._encerrar_cancelada()
                    break
                if not self._aguardar_retomada():
                    self._encerrar_cancelada()
                    break

                self._mudar_estado("decidindo", f"Decidindo o passo {passo}")
                decisao = self._decidir(imagem_modelo)
                if self._cancelar.is_set():
                    self._encerrar_cancelada()
                    break
                if not self._aguardar_retomada():
                    self._encerrar_cancelada()
                    break
                motivo_watchdog = self._motivo_watchdog()
                if motivo_watchdog:
                    if not self._orientar_apos_limite(motivo_watchdog):
                        self._encerrar_watchdog(motivo_watchdog)
                        break
                    # A resposta pode mudar o objetivo: descarte a decisão antiga.
                    continue
                if not decisao:
                    if self._falhas_decisao_consecutivas() >= MAX_PASSOS_SEM_DECISAO:
                        self._encerrar_erro("O modelo não devolveu uma decisão válida.")
                        break
                    continue
                self._absorver_reflexao(decisao, passo)

                tipo = str(decisao.get("acao") or "").strip().lower()
                if tipo == "concluido":
                    if self.verificar_resultado:
                        with self._medir("auditoria_final"):
                            confirmado, detalhe = self._auditar_conclusao()
                        if not confirmado:
                            self._verificacoes_finais_recusadas += 1
                            self._registrar(
                                f"AUDITORIA FINAL: resultado não comprovado — {detalhe}. "
                                "Continue a tarefa ou informe que não foi possível confirmar."
                            )
                            if self._verificacoes_finais_recusadas >= 3:
                                if self.renovar_limites and self._orientar_apos_limite(
                                    "Não consegui comprovar a conclusão após três verificações: " + detalhe):
                                    self._verificacoes_finais_recusadas = 0
                                    continue
                                self._encerrar_erro(
                                    "Não consegui confirmar na tela que a tarefa foi concluída: "
                                    + detalhe
                                )
                                break
                            continue
                    mensagem = str(decisao.get("mensagem") or "Pronto, terminei!")
                    self._mudar_estado("concluido", mensagem)
                    self._falar(mensagem)
                    break
                if tipo == "erro":
                    self._encerrar_erro(str(decisao.get("mensagem") or "Não consegui continuar."))
                    break

                if tipo == "vigiar":
                    with self._medir("vigia"):
                        continuar, detalhe = self._vigiar(decisao, imagem)
                    if self._cancelar.is_set():
                        self._encerrar_cancelada()
                        break
                    if not continuar:
                        self._encerrar_limite_vigia(detalhe)
                        break
                    # A tela mudou (ou o prazo venceu): repetir a mesma ação depois é legítimo.
                    self._assinatura_anterior = ""
                    self._repeticoes = 0
                    self._registrar(f"Passo {passo}: VIGIA — {detalhe}")
                    self._publicar()
                    continue

                assinatura = self._assinatura_acao(decisao)
                if self._eh_repeticao_bloqueada(assinatura, decisao, passo):
                    self._falhas_operacionais += 1
                    continue

                descricao = str(decisao.get("descricao") or tipo)
                with self._lock:
                    self.estado.ultima_acao = descricao
                self._abrir_passo_painel(passo, tipo, decisao, imagem)
                self._mudar_estado("executando", descricao)
                interferencia = self._conferir_entrada_do_vitor()
                if interferencia:
                    self._fechar_passo_painel(False, interferencia, decisao)
                    self._registrar(f"Passo {passo}: {interferencia}")
                    self._publicar()
                    continue
                with self._medir("execucao"):
                    if tipo == "sequencia":
                        sucesso, detalhe = self._executar_sequencia(decisao)
                    else:
                        sucesso, detalhe = self._executar_acao(decisao)
                self._fechar_passo_painel(sucesso, detalhe, decisao)
                if sucesso:
                    self._falhas_operacionais = 0
                    acao_util = tipo not in {"esperar", "mover_mouse"}
                    progresso = acao_util and (not self.renovar_limites or tipo == "ferramenta")
                    self._registrar(f"Passo {passo}: OK — {descricao}", progresso=progresso)
                    if acao_util:
                        self._imagem_antes_ultima_acao = imagem
                        self._aguarda_progresso_visual = self.renovar_limites and tipo != "ferramenta"
                        self._verificacoes_finais_recusadas = 0
                    if tipo in {"trocar_janela", "abrir_app", "clicar_tarefa", "ativar_janela"}:
                        self._contexto_telas.append(f"Passo {passo}: {descricao}")
                else:
                    self._falhas_operacionais += 1
                    mensagem_falha = detalhe or descricao
                    self._registrar(
                        f"Passo {passo}: FALHA em {tipo} — {mensagem_falha}. "
                        "Tente uma abordagem diferente.",
                    )
                    # A falha operacional precisa aparecer no painel enquanto o
                    # agente decide a alternativa; antes ela existia somente no
                    # histórico enviado ao modelo e parecia que nada acontecia.
                    with self._lock:
                        self.estado.mensagem = f"Falha ao executar {tipo}"
                        self.estado.erro = mensagem_falha
                        self.estado.atualizado_em = time.time()
                self._publicar()
                pausa = self._pausa_apos_acao(decisao, sucesso)
                if pausa and not self.backend.esperar(pausa, self._cancelar):
                    self._encerrar_cancelada()
                    break
            else:
                if self._cancelar.is_set():
                    self._encerrar_cancelada()
                else:
                    mensagem = f"Atingi o limite de {self.estado.max_passos} passos sem concluir."
                    self._mudar_estado("limite", mensagem, mensagem)
                    self._falar(mensagem)
        except Exception as exc:  # noqa: BLE001
            self._encerrar_erro(f"Falha inesperada no agente: {type(exc).__name__}: {exc}")
        finally:
            self._cursor.restaurar()
            if self._overlay is not None:
                self._overlay.encerrar()
            if self._vigia_entrada is not None:
                self._vigia_entrada.parar()
            try:
                self.backend.fechar()
            except Exception:
                pass
            self._finalizou.set()
        return self.retrato()

    def pausar(self) -> bool:
        with self._lock:
            if not self.estado.ativo or not self._executar.is_set():
                return False
            self._executar.clear()
            self._iniciar_espera()
        self._mudar_estado("pausado", "Agente pausado")
        return True

    def retomar(self) -> bool:
        with self._lock:
            if not self.estado.ativo or self._executar.is_set():
                return False
            # O tempo pausado não conta como ausência de progresso.
            self._terminar_espera()
            self._executar.set()
        self._mudar_estado("rodando", "Continuando")
        return True

    def cancelar(self) -> bool:
        with self._lock:
            if not self.estado.ativo:
                return False
            self._cancelar.set()
            self._executar.set()
        self._mudar_estado("cancelando", "Cancelando o agente")
        return True

    def aguardar(self, timeout: Optional[float] = None) -> bool:
        return self._finalizou.wait(timeout)

    def enviar_mensagem(self, mensagem: str) -> bool:
        mensagem = (mensagem or "").strip()
        if not mensagem or not self.retrato()["ativo"]:
            return False
        with self._lock:
            if self._pergunta_descricao:
                self._pergunta_resposta = mensagem
                self._pergunta_evento.set()
                return True
            confirmacao_pendente = bool(self._confirmacao_destrutiva_descricao)
        if confirmacao_pendente:
            resposta = self._ler_confirmacao_explicita(mensagem)
            if resposta is None:
                self._registrar(
                    "CONFIRMAÇÃO DESTRUTIVA AMBÍGUA: responda exatamente 'sim, confirmo' "
                    "ou 'não, cancelar'."
                )
                self._mudar_estado(
                    "aguardando_confirmacao",
                    "Resposta ambígua. Diga 'sim, confirmo' ou 'não, cancelar'.",
                )
                return True
            with self._lock:
                self._confirmacao_destrutiva_resposta = resposta
                self._confirmacao_destrutiva_evento.set()
            return True
        self._mensagens.put(mensagem)
        return True

    # ── watchdog e decisão ───────────────────────────────────────

    def _aguardar_retomada(self) -> bool:
        while not self._executar.wait(0.1):
            if self._cancelar.is_set():
                return False
        return not self._cancelar.is_set()

    def _motivo_watchdog(self) -> str:
        if self._espera_nivel:
            return ""
        agora = self._relogio()
        if agora - self._ultimo_progresso > self.timeout_sem_progresso:
            return f"Sem progresso por mais de {self.timeout_sem_progresso:.0f}s"
        if self._falhas_operacionais >= 5:
            return "Cinco ações falharam consecutivamente; preciso mudar a abordagem"
        if agora - self._inicio_mono > self._orcamento_tempo:
            if self.renovar_limites and self._progresso_tempo > 0 and self._falhas_operacionais < 3:
                self._orcamento_tempo = agora - self._inicio_mono + self.timeout_total
                self._progresso_tempo = 0
                self._registrar("TEMPO RENOVADO: houve progresso; continuando a mesma tarefa.")
            else:
                return f"Tempo total excedeu {self._orcamento_tempo:.0f}s sem progresso suficiente"
        return ""

    def _iniciar_espera(self) -> None:
        with self._lock:
            if self._espera_nivel == 0:
                self._espera_inicio = self._relogio()
            self._espera_nivel += 1

    def _terminar_espera(self) -> None:
        with self._lock:
            if self._espera_nivel <= 0:
                return
            self._espera_nivel -= 1
            if self._espera_nivel == 0:
                duracao = max(0.0, self._relogio() - self._espera_inicio)
                self._inicio_mono += duracao
                self._ultimo_progresso += duracao

    def _passos(self):
        passo = 0
        while not self._cancelar.is_set():
            if passo >= self.estado.max_passos:
                if not self.renovar_limites:
                    return
                if not (self._progresso_passos > 0 and self._falhas_operacionais < 3):
                    if not self._orientar_apos_limite("Cheguei ao checkpoint de passos sem progresso suficiente"):
                        return
                with self._lock:
                    self.estado.max_passos += self.max_passos
                    self._progresso_passos = 0
                self._registrar("PASSOS RENOVADOS: continuando a tarefa existente, sem reiniciá-la.")
            passo += 1
            yield passo

    def _orientar_apos_limite(self, motivo: str) -> bool:
        if not self.renovar_limites or self._cancelar.is_set():
            return False
        ok, resposta = self._perguntar_vitor(
            motivo + ". Quer que eu continue tentando? Pode responder sim ou orientar outra abordagem.", "problema")
        if not ok or self._ler_confirmacao_explicita(resposta) is False:
            return False
        self._inicio_mono = self._ultimo_progresso = self._relogio()
        self._orcamento_tempo = self.timeout_total
        self._falhas_operacionais = 0
        self._registrar("ORIENTAÇÃO NO CHECKPOINT: " + resposta)
        self._mensagens.put(resposta)
        return True

    @staticmethod
    def _area_vigia(texto: Any) -> Optional[tuple]:
        """'C2:F5' (células da grade, inclusive) -> proporções (x0, y0, x1, y1)."""
        partes = [p.strip().upper() for p in str(texto or "").split(":") if p.strip()]
        if len(partes) != 2:
            return None
        cantos = [SessaoAgenteUI._coordenada_grade(p, 0, 0) for p in partes]
        if any(None in c for c in cantos):
            return None
        # Cada célula ocupa 0,1 da tela: o retângulo vai do canto da menor ao fim da maior.
        x0, x1 = min(c[0] for c in cantos), max(c[0] for c in cantos) + 0.1
        y0, y1 = min(c[1] for c in cantos), max(c[1] for c in cantos) + 0.1
        return (round(x0, 4), round(y0, 4), round(min(1.0, x1), 4), round(min(1.0, y1), 4))

    def _vigiar(self, decisao: dict, imagem_base: Any) -> tuple[bool, str]:
        """Dorme e compara capturas sem chamar o modelo; volta quando a tela muda.

        Volta (True, motivo) quando a área vigiada mudou, quando chegou instrução
        do Vitor ou quando o prazo da espera venceu sem mudança. (False, motivo)
        só quando a vigia acumulada da tarefa passou do teto: aí a tarefa encerra.
        """
        try:
            intervalo = float(decisao.get("intervalo", 30))
        except (TypeError, ValueError):
            intervalo = 30.0
        intervalo = min(VIGIA_INTERVALO_MAX, max(VIGIA_INTERVALO_MIN, intervalo))
        try:
            espera_max = float(decisao.get("espera_max", 1800))
        except (TypeError, ValueError):
            espera_max = 1800.0
        espera_max = min(VIGIA_ESPERA_MAX, max(intervalo, espera_max))
        area = self._area_vigia(decisao.get("area"))
        descricao = str(decisao.get("descricao") or "algo mudar na tela")[:160]
        with self._lock:
            restante_total = VIGIA_TOTAL_MAX - self._vigia_acumulada
            self.estado.modo_vigia = True
        if restante_total <= 0:
            return False, (f"vigiei por {VIGIA_TOTAL_MAX / 3600:.0f} h no total sem o critério de "
                           "parada acontecer; encerrei para não ficar capturando indefinidamente")
        espera_max = min(espera_max, restante_total)
        base = _miniatura_vigia(imagem_base, area)
        # Ruído de fundo (relógio, contador, cursor piscando): a primeira olhada mede quanto
        # a área muda sozinha, e o limiar passa a ser bem acima disso. Uma janela nova cobre
        # muito mais que esse ruído; uma mudança grande já na primeira olhada acorda direto.
        limiar = VIGIA_FRACAO_MUDANCA
        olhadas = 0
        inicio = time.monotonic()
        self._iniciar_espera()
        try:
            while True:
                decorrido = time.monotonic() - inicio
                if decorrido >= espera_max:
                    return True, (f"nada mudou em {decorrido / 60:.0f} min de vigia ({olhadas} olhadas); "
                                  "confira a tela e decida se continua vigiando")
                proxima = min(intervalo, espera_max - decorrido)
                self._mudar_estado("vigiando", f"Vigiando: {descricao}. Próxima olhada em {proxima:.0f}s")
                fim = time.monotonic() + proxima
                while time.monotonic() < fim:
                    if not self.backend.esperar(min(1.0, fim - time.monotonic()), self._cancelar):
                        return True, "cancelada durante a vigia"
                    if not self._executar.is_set() and not self._aguardar_retomada():
                        return True, "cancelada durante a vigia"
                    if not self._mensagens.empty():
                        return True, "acordei com uma instrução nova do Vitor"
                olhadas += 1
                with self._medir("vigia_captura"):
                    atual = _miniatura_vigia(self.backend.capturar_tela_com_grade(), area)
                fracao = _fracao_mudada(base, atual)
                if olhadas == 1 and fracao < VIGIA_RUIDO_MAX:
                    limiar = max(limiar, min(2 * VIGIA_RUIDO_MAX, 3 * fracao))
                    continue
                if fracao >= limiar:
                    return True, (f"a tela mudou ({fracao * 100:.1f}% da área vigiada) depois de "
                                  f"{(time.monotonic() - inicio):.0f}s; aja no que apareceu e volte a vigiar "
                                  "se o critério ainda não foi atingido")
        finally:
            with self._lock:
                self._vigia_acumulada += time.monotonic() - inicio
            self._terminar_espera()

    def _encerrar_limite_vigia(self, motivo: str) -> None:
        self._mudar_estado("limite", motivo, motivo)
        self._falar(f"Parei de vigiar: {motivo}.")

    def _encerrar_watchdog(self, motivo: str) -> None:
        self._mudar_estado("watchdog", motivo, motivo)
        self._falar(f"Parei por segurança: {motivo}.")

    def _encerrar_cancelada(self) -> None:
        self._mudar_estado("cancelado", "Cancelado pelo usuário")

    def _encerrar_erro(self, mensagem: str) -> None:
        self._mudar_estado("erro", mensagem, mensagem)
        self._falar(mensagem)

    def _consumir_mensagens(self) -> None:
        while True:
            try:
                mensagem = self._mensagens.get_nowait()
            except queue.Empty:
                return
            self._registrar(
                f"INSTRUÇÃO AO VIVO DO USUÁRIO: {mensagem}. Ajuste o próximo passo imediatamente.",
                progresso=True,
            )

    @staticmethod
    def _texto_normalizado(texto: Any) -> str:
        texto = unicodedata.normalize("NFKD", str(texto or "").strip().lower())
        texto = "".join(c for c in texto if not unicodedata.combining(c))
        return " ".join("".join(c if c.isalnum() else " " for c in texto).split())

    def _nome_app_decidido(self, nome: str) -> str:
        """Corrige navegador presumido pelo modelo, respeitando pedido explícito."""
        chave = self._texto_normalizado(nome)
        nomes = {
            "chrome": ("chrome", "google chrome"),
            "edge": ("edge", "microsoft edge"),
            "firefox": ("firefox",),
            "brave": ("brave", "brave browser"),
        }
        familia = next((f for f, aliases in nomes.items() if chave in aliases), "")
        if not familia:
            return nome
        objetivo = self._texto_normalizado(self.estado.objetivo)
        if any(alias in objetivo.split(" ") for alias in nomes[familia]):
            return nome
        padrao, _ = navegador_padrao_linux()
        return "navegador padrão" if padrao and padrao.casefold() != familia else nome

    @classmethod
    def _ler_confirmacao_explicita(cls, mensagem: str) -> Optional[bool]:
        """Aceita somente respostas inequívocas; texto ambíguo nunca libera a ação."""
        texto = cls._texto_normalizado(mensagem)
        positivas = {
            "sim", "sim confirmo", "confirmo", "pode confirmar", "pode executar",
            "pode prosseguir", "autorizo", "eu autorizo", "sim pode",
        }
        negativas = {
            "nao", "nao cancelar", "cancelar", "cancela", "nao confirmo",
            "nao execute", "nao pode", "pare", "parar",
        }
        if texto in positivas:
            return True
        if texto in negativas:
            return False
        return None

    def _decidir(self, imagem: Any) -> Optional[dict]:
        for tentativa in range(1, 4):
            try:
                extras = {}
                if self.decisor is _decisor_padrao or getattr(self.decisor, "aceita_percepcao", False):
                    from agente_ui_catalogo import catalogo
                    extras["catalogo_ferramentas"] = (
                        [] if isinstance(imagem, (list, tuple)) and len(imagem) > 1
                        else catalogo(self._dominios_ferramentas, self._ferramentas_abertas)
                    )
                    extras["resultados_ferramentas"] = list(self._resultados_ferramentas)
                    if not (isinstance(imagem, (list, tuple)) and len(imagem) > 1):
                        if self._percepcao_atual and self._percepcao_atual.elementos:
                            extras["elementos_texto"] = self._percepcao_atual.texto()
                        if MEMORIA_VISUAL and self._memoria_visual:
                            extras["imagens_anteriores"] = list(self._memoria_visual)[-MEMORIA_VISUAL:]
                fase = "modelo_verificacao" if isinstance(imagem, (list, tuple)) and len(imagem) > 1 else "modelo_decisao"
                with self._medir(fase):
                    decisao = self.decisor(
                        imagem,
                        self.estado.objetivo,
                        (list(self._resultados_ferramentas) if not extras else []) + list(self._historico),
                        list(self._contexto_telas),
                        self._contexto_fixo,
                        **extras,
                    )
            except Exception as exc:  # noqa: BLE001
                decisao = None
                print(f"[AGENTE_UI] decisão falhou ({tentativa}/3): {exc}")
            if isinstance(decisao, dict) and decisao.get("acao"):
                return decisao
            if tentativa < 3 and not self.backend.esperar(0.05, self._cancelar):
                return None
        self._registrar("FALHA: modelo não retornou JSON de ação válido")
        return None

    # ── percepção, reflexão e painel ─────────────────────────────

    def _perceber(self, imagem: Any) -> Any:
        """Marca os elementos reais na captura; sem percepção, devolve a própria captura."""
        self._percepcao_atual = None
        if self.percepcao is None or not isinstance(imagem, str):
            return imagem
        try:
            with self._medir("percepcao"):
                resultado = self.percepcao.perceber(imagem, self.backend.geometria())
        except Exception as exc:  # noqa: BLE001 - a grade continua valendo
            print(f"[AGENTE_UI] percepção falhou, sigo só com a grade: {exc}")
            return imagem
        self._percepcao_atual = resultado
        with self._lock:
            self.estado.percepcao = {
                "elementos": len(resultado.elementos),
                "fontes": list(resultado.fontes),
                "duracao": round(float(resultado.duracao), 2),
            }
        return resultado.imagem

    def _absorver_reflexao(self, decisao: dict, passo: int) -> None:
        """Reflexão por passo (Agent S): o modelo julga a ação anterior antes da próxima."""
        reflexao = str(decisao.get("reflexao") or "").strip()[:300]
        pensamento = str(decisao.get("pensamento") or "").strip()[:300]
        funcionou = decisao.get("anterior_funcionou")
        with self._lock:
            self.estado.pensamento = pensamento
            if funcionou is False and self.estado.passos and self.estado.passos[-1].get("resultado") == "ok":
                self.estado.passos[-1]["resultado"] = "sem_efeito"
        if funcionou is False:
            self._sem_efeito_seguidos += 1
        elif funcionou is True:
            self._sem_efeito_seguidos = 0
        if reflexao:
            self._registrar(f"REFLEXÃO antes do passo {passo}: {reflexao}")
        if self._sem_efeito_seguidos >= 2:
            self._registrar(
                "ALERTA DE LOOP: as últimas ações não tiveram efeito visível. Troque de "
                "estratégia (outro elemento, atalho de teclado, ferramenta) ou pergunte ao Vitor."
            )

    def _abrir_passo_painel(self, passo: int, tipo: str, decisao: dict, imagem: Any) -> None:
        self._imagem_passo = imagem
        if MEMORIA_VISUAL and isinstance(imagem, str):
            reduzida = miniatura_passo(imagem, self.backend.geometria(), largura_max=640)
            if reduzida:
                self._memoria_visual.append(reduzida)
        entrada = {
            "numero": passo,
            "acao": tipo,
            "descricao": str(decisao.get("descricao") or tipo)[:200],
            "pensamento": str(decisao.get("pensamento") or "").strip()[:300],
            "reflexao": str(decisao.get("reflexao") or "").strip()[:300],
            "resultado": "executando",
            "detalhe": "",
            "alvo": "",
            "miniatura": "",
            "hora": time.time(),
        }
        with self._lock:
            self.estado.passos.append(entrada)
            del self.estado.passos[:-MAX_PASSOS_PAINEL]
        self._publicar()

    def _fechar_passo_painel(self, sucesso: bool, detalhe: str, decisao: dict) -> None:
        miniatura = ""
        if isinstance(self._imagem_passo, str):
            miniatura = miniatura_passo(self._imagem_passo, self.backend.geometria(),
                                        decisao.get("_alvo_caixa"))
        with self._lock:
            if not self.estado.passos:
                return
            self.estado.passos[-1].update(
                resultado="ok" if sucesso else "falha",
                detalhe=str(detalhe or "")[:240],
                alvo=str(decisao.get("_alvo_rotulo") or ""),
                miniatura=miniatura,
            )
            for antigo in self.estado.passos[:-MINIATURAS_PAINEL]:
                antigo["miniatura"] = ""

    def _resolver_alvo(self, decisao: dict) -> tuple[bool, str]:
        """Traduz "elemento" (número marcado) ou "alvo" (descrição) numa posição.

        Ordem: número marcado > nome único na acessibilidade > localizador visual.
        Sem nenhum dos dois campos, a célula da grade segue como antes.
        """
        if "_rx" in decisao:
            return True, ""
        percepcao = self._percepcao_atual
        elementos = percepcao.elementos if percepcao else []
        elemento = None
        if decisao.get("elemento") not in (None, ""):
            elemento = percepcao.por_numero(decisao["elemento"]) if percepcao else None
            if elemento is None:
                return False, (
                    f"o elemento {decisao.get('elemento')} não está marcado nesta captura; "
                    "use outro número, descreva o 'alvo' ou use a célula"
                )
        elif str(decisao.get("alvo") or "").strip() and not decisao.get("celula"):
            alvo = str(decisao["alvo"]).strip()
            elemento = localizar_por_nome(elementos, alvo)
            if elemento is None:
                self._mudar_estado("localizando", f"Procurando na tela: {alvo}")
                try:
                    with self._medir("modelo_localizacao"):
                        achado = self.localizador(
                            percepcao.imagem if percepcao else self._imagem_passo,
                            alvo, percepcao.texto() if percepcao else "",
                        )
                except Exception as exc:  # noqa: BLE001
                    print(f"[AGENTE_UI] localizador falhou: {exc}")
                    achado = None
                if not isinstance(achado, dict) or achado.get("encontrado") is False:
                    motivo = str(achado.get("motivo") or "") if isinstance(achado, dict) else ""
                    return False, f"não achei '{alvo}' na tela" + (f": {motivo}" if motivo else "")
                if achado.get("elemento") not in (None, "") and percepcao:
                    elemento = percepcao.por_numero(achado["elemento"])
                if elemento is None:
                    if not achado.get("celula"):
                        return False, f"o localizador não devolveu posição válida para '{alvo}'"
                    for chave in ("celula", "offset_x", "offset_y"):
                        if chave in achado:
                            decisao[chave] = achado[chave]
                    decisao["_alvo_rotulo"] = f"{alvo} (grade {str(achado['celula']).upper()})"
                    return True, ""
        if elemento is None:
            return True, ""
        decisao["_elemento"] = elemento
        decisao["_rx"], decisao["_ry"] = elemento.centro
        decisao["_alvo_caixa"] = (elemento.x, elemento.y, elemento.largura, elemento.altura)
        decisao["_alvo_rotulo"] = elemento.rotulo()
        decisao["_posicao_exata"] = elemento.posicao_confiavel and elemento.fonte == "acessibilidade"
        return True, ""

    def _falhas_decisao_consecutivas(self) -> int:
        total = 0
        for item in reversed(self._historico):
            if item.startswith("FALHA: modelo"):
                total += 1
            else:
                break
        return total

    def _auditar_conclusao(self) -> tuple[bool, str]:
        self._mudar_estado("verificando", "Conferindo se a tarefa terminou de verdade")
        try:
            imagem_atual = self.backend.capturar_tela()
            resultado = self.verificador_resultado(
                imagem_atual, self.estado.objetivo, list(self._resultados_ferramentas) + list(self._historico),
                self._imagem_antes_ultima_acao,
            )
        except Exception as exc:  # noqa: BLE001
            return False, f"falha na verificação visual: {exc}"
        if self._cancelar.is_set():
            return False, "verificação cancelada"
        if not isinstance(resultado, dict):
            return False, "verificador não devolveu um resultado válido"
        try:
            confianca = float(resultado.get("confianca", 0))
        except (TypeError, ValueError):
            confianca = 0.0
        evidencia = str(resultado.get("evidencia") or "").strip()
        if resultado.get("concluido") is True and confianca >= 0.8 and len(evidencia) >= 12:
            rotulo = "RESULTADO CONFIRMADO POR FERRAMENTA" if resultado.get("fonte") == "ferramenta" else "RESULTADO VISÍVEL CONFIRMADO"
            self._registrar(f"{rotulo}: {evidencia}", progresso=True)
            return True, evidencia
        detalhe = str(resultado.get("proximo_passo") or evidencia or "sem evidência suficiente").strip()
        return False, detalhe

    @staticmethod
    def _assinatura_acao(decisao: dict) -> str:
        campos = {
            "acao": decisao.get("acao"),
            "celula": str(decisao.get("celula") or "").upper(),
            "offset_x": decisao.get("offset_x"),
            "offset_y": decisao.get("offset_y"),
            "x": decisao.get("x"),
            "y": decisao.get("y"),
            "elemento": decisao.get("elemento"),
            "alvo": decisao.get("alvo"),
            "texto": decisao.get("texto"),
            "direcao": decisao.get("direcao"),
            "ferramenta": decisao.get("ferramenta") or decisao.get("nome"),
            "argumentos": decisao.get("argumentos"),
            "passos": decisao.get("passos"),
        }
        return json.dumps(campos, ensure_ascii=False, sort_keys=True, default=str)

    def _eh_repeticao_bloqueada(self, assinatura: str, decisao: dict, passo: int) -> bool:
        # Pausar ou posicionar o cursor não torna um terceiro clique no mesmo
        # alvo mais confiável. Preserve a assinatura através dessas ações.
        tipo = str(decisao.get("acao") or "").lower()
        if (tipo in {"esperar", "mover_mouse"}
                and self._ultimo_tipo_assinatura in {
                    "clicar", "clicar_celula", "clicar_tarefa", "clicar_direito", "duplo_clique",
                }):
            return False
        if assinatura == self._assinatura_anterior:
            self._repeticoes += 1
        else:
            self._assinatura_anterior = assinatura
            self._ultimo_tipo_assinatura = tipo
            self._repeticoes = 1
            return False
        if self._repeticoes < 3:
            return False
        tipo = str(decisao.get("acao") or "ação")
        self._registrar(
            f"Passo {passo}: ⚠️ LOOP DETECTADO — ANTI-LOOP: a mesma ação estrutural "
            f"'{tipo}' foi pedida "
            f"{self._repeticoes} vezes. Não a execute novamente; avance ou tente outra abordagem.",
        )
        self._publicar()
        return True

    # ── tradução de ações ────────────────────────────────────────

    @staticmethod
    def _coordenada_grade(
        celula: str, offset_x: Any = 50, offset_y: Any = 50,
    ) -> tuple[Optional[float], Optional[float]]:
        """Converte célula + offsets em proporções normalizadas da saída (0–1)."""
        celula = str(celula or "").strip().upper()
        if len(celula) < 2 or celula[0] not in "ABCDEFGHIJ" or not celula[1:].isdigit():
            return None, None
        coluna = ord(celula[0]) - ord("A")
        linha = int(celula[1:])
        if not 0 <= linha <= 9:
            return None, None
        try:
            proporcao_x = min(100.0, max(0.0, float(offset_x))) / 100.0
            proporcao_y = min(100.0, max(0.0, float(offset_y))) / 100.0
        except (TypeError, ValueError):
            return None, None
        return (
            (coluna + proporcao_x) / 10.0,
            (linha + proporcao_y) / 10.0,
        )

    def _coordenadas(self, decisao: dict) -> tuple[Optional[int], Optional[int]]:
        if "_rx" in decisao and "_ry" in decisao:
            return int(decisao["_rx"]), int(decisao["_ry"])
        proporcao_x, proporcao_y = self._coordenada_grade(
            decisao.get("celula", ""),
            decisao.get("offset_x", 50),
            decisao.get("offset_y", 50),
        )
        geometria = self.backend.geometria()
        esquerda = int(geometria.get("left", 0))
        topo = int(geometria.get("top", 0))
        largura = max(1, int(geometria["width"]))
        altura = max(1, int(geometria["height"]))

        if proporcao_x is not None and proporcao_y is not None:
            # A grade é normalizada, portanto independe do tamanho em pixels do
            # PNG e funciona igualmente em 16:9, 5:4 e saídas escaladas. O clamp
            # é necessário porque J9 + offset 100 representa a borda externa.
            # O epsilon só neutraliza resíduos binários como 0.35*1440 =
            # 503.99999999999994; não arredonda posições genuinamente fracionárias.
            rx = esquerda + min(largura - 1, max(0, int(proporcao_x * largura + 1e-9)))
            ry = topo + min(altura - 1, max(0, int(proporcao_y * altura + 1e-9)))
            return rx, ry

        if "x" in decisao and "y" in decisao:
            try:
                x, y = int(decisao["x"]), int(decisao["y"])
            except (TypeError, ValueError):
                return None, None
            # Compatibilidade com respostas legadas em coordenadas 1280x720.
            rx = esquerda + min(largura - 1, max(0, int(x * largura / IMG_W)))
            ry = topo + min(altura - 1, max(0, int(y * altura / IMG_H)))
            return rx, ry
        return None, None

    @staticmethod
    def _tem_offsets_finos(decisao: dict) -> bool:
        """No modo verificado, centro implícito de célula não é preciso o bastante."""
        return (
            ("offset_x" in decisao and "offset_y" in decisao)
            or ("x" in decisao and "y" in decisao)
            or ("_rx" in decisao and "_ry" in decisao)
        )

    @classmethod
    def _eh_acao_destrutiva(cls, decisao: dict) -> bool:
        """Reconhece a confirmação final destrutiva mesmo se a flag for omitida."""
        if decisao.get("destrutiva") is True:
            return True
        descricao = cls._texto_normalizado(
            " ".join(str(decisao.get(campo) or "") for campo in ("descricao", "texto"))
        )
        termos_finais = (
            "confirmar desinstalacao", "desinstalar agora", "confirmar exclusao",
            "excluir permanentemente", "apagar permanentemente", "remover definitivamente",
            "excluir definitivamente", "apagar definitivamente", "esvaziar lixeira",
            "formatar disco", "deletar conta", "excluir conta definitivamente",
        )
        return any(termo in descricao for termo in termos_finais)

    def _aprovar_permissao(self, pedido: dict) -> str:
        """Callback de permissoes: usa a confirmação falada do agente visual."""
        descricao = " — ".join(x for x in (str(pedido.get("detalhe") or ""),
                                            str(pedido.get("motivo") or "")) if x)
        autorizado, _ = self._autorizar_acao_destrutiva(
            {"destrutiva": True, "descricao": descricao or "ação que precisa de aprovação"})
        if self._cancelar.is_set():
            return "nao"
        return "sim" if autorizado else "nao"

    ROTULO_PERGUNTA = "Pergunta do AGENTE VISUAL (não da Emily)"

    def _abrir_cartao_confirmacao(self, pergunta: str, fechar: threading.Event) -> None:
        """Mostra a confirmação destrutiva como cartão no chat, com dono claro.

        Antes ela só era falada e ficava no estado: se o Vitor não ouviu, o
        agente esperava em silêncio. A resposta do cartão vai só para este
        agente, nunca vira turno da Emily. Sem interface, segue só por voz.
        """
        texto = f"{self.ROTULO_PERGUNTA}: {pergunta}"

        def rodar():
            try:
                import interface_web
                resposta = interface_web.perguntar_usuario_tarefa(
                    texto, "duvida", cancelar=fechar,
                    resposta_externa=lambda: "" if fechar.is_set() else None)
            except Exception as exc:  # noqa: BLE001
                self._registrar(f"Cartão de confirmação indisponível: {exc}")
                return
            if fechar.is_set() or not resposta or resposta.startswith(
                    ("Não consegui abrir a pergunta", "Pergunta cancelada", "O Vitor não")):
                return
            if self._ler_confirmacao_explicita(resposta) is None:
                resposta = "não"  # cartão respondido de forma ambígua: nunca libera
            self.enviar_mensagem(resposta)

        threading.Thread(target=rodar, name="agente-ui-cartao", daemon=True).start()

    def _autorizar_acao_destrutiva(self, decisao: dict) -> tuple[bool, str]:
        if not self._eh_acao_destrutiva(decisao):
            return True, ""

        descricao = str(decisao.get("descricao") or decisao.get("texto") or "ação destrutiva").strip()
        chave = self._texto_normalizado(descricao)
        if chave in self._destrutivas_negadas:
            return False, "ação destrutiva já negada pelo usuário nesta sessão"

        with self._lock:
            self._confirmacao_destrutiva_descricao = descricao
            self._confirmacao_destrutiva_resposta = None
            self._confirmacao_destrutiva_evento.clear()
        pergunta = (
            f"A ação '{descricao}' pode apagar ou remover dados. "
            "Confirma a execução? Responda 'sim, confirmo' ou 'não, cancelar'."
        )
        self._registrar(f"CONFIRMAÇÃO HUMANA NECESSÁRIA: {descricao}")
        self._mudar_estado("aguardando_confirmacao", pergunta)
        self._falar(pergunta, natural=False)
        fechar_cartao = threading.Event()
        self._abrir_cartao_confirmacao(pergunta, fechar_cartao)

        detalhe = ""
        limite = time.monotonic() + self.timeout_confirmacao_destrutiva
        while not self._confirmacao_destrutiva_evento.wait(0.1):
            if self._cancelar.is_set():
                detalhe = "cancelada enquanto aguardava confirmação humana"
                break
            if time.monotonic() >= limite:
                detalhe = "confirmação humana expirou; ação destrutiva cancelada"
                break
        else:
            with self._lock:
                resposta = self._confirmacao_destrutiva_resposta
            if resposta is True:
                self._registrar(f"AÇÃO DESTRUTIVA AUTORIZADA explicitamente: {descricao}")
            else:
                detalhe = "ação destrutiva negada pelo usuário"
                self._destrutivas_negadas.add(chave)

        fechar_cartao.set()
        with self._lock:
            self._confirmacao_destrutiva_descricao = ""
            self._confirmacao_destrutiva_resposta = None
            self._confirmacao_destrutiva_evento.clear()
        if not detalhe and not self._cancelar.is_set():
            self._mudar_estado("executando", "Executando a ação autorizada")
        return not detalhe, detalhe

    def _usa_janelas_windows(self) -> bool:
        return os.name == "nt" and type(self.backend).__name__ == "BackendPyAutoGUI"

    def _esc_fisico(self) -> None:
        """Esc no teclado de verdade: para a tarefa na hora, como no ChatGPT."""
        if self.estado.ativo:
            print("[AGENTE_UI] Esc físico: cancelando a tarefa")
            self._registrar("O Vitor apertou Esc no teclado: tarefa cancelada por ele.")
            self.cancelar()

    def _conferir_entrada_do_vitor(self) -> str:
        """Se o Vitor mexeu no mouse ou no teclado desde a captura, espera e manda olhar de novo.

        A captura em que a decisão se baseou pode estar velha: ele pode ter
        trocado de janela, rolado ou fechado algo. Devolve o motivo, ou "".
        """
        vigia = self._vigia_entrada
        if vigia is None or not vigia.ativo:
            return ""
        if vigia.contagem() == self._entrada_vista:
            return ""
        self._mudar_estado("rodando", "Esperando você largar o mouse")
        largou = vigia.esperar_vitor_largar(self._cancelar)
        self._entrada_vista = vigia.contagem()
        if not largou:
            return "o Vitor continua usando o mouse/teclado; a ação foi adiada para não atrapalhar"
        return ("o Vitor mexeu no mouse ou no teclado depois da captura; a ação não foi feita. "
                "Olhe a tela nova antes de decidir")

    def _trazer_alvo_para_frente(self) -> None:
        """Antes de olhar, garante que a janela de trabalho está na frente."""
        if os.name != "nt" or not self._janela_alvo:
            return
        try:
            import janelas_windows
            if janelas_windows.janela_em_foco() == self._janela_alvo:
                return
            if not janelas_windows.trazer_para_frente(self._janela_alvo):
                self._registrar(f"A janela '{self._titulo_alvo}' não veio para a frente; "
                                "confira na captura onde ela está.")
        except Exception as exc:  # noqa: BLE001
            print(f"[AGENTE_UI] não consegui trazer a janela alvo: {exc}")
        # Depois de qualquer troca, a captura e o vigia recomeçam do zero.
        if self._vigia_entrada is not None:
            self._entrada_vista = self._vigia_entrada.contagem()

    def _definir_alvo(self, janela: Any) -> None:
        self._janela_alvo = int(getattr(janela, "hwnd", 0) or 0)
        self._titulo_alvo = str(getattr(janela, "titulo", "") or "")
        if self._titulo_alvo:
            self._contexto_telas.append(f"Trabalhando na janela: {self._titulo_alvo}")

    def _mostrar_cursor_em(self, x: Any, y: Any) -> None:
        """Leva o cursor animado até o alvo e espera ele chegar (só no Windows)."""
        if self._overlay is None or x is None or y is None:
            return
        try:
            from cursor_overlay_windows import duracao_viagem
            anterior = self._posicao_cursor
            self._overlay.ir(int(x), int(y))
            self._posicao_cursor = (int(x), int(y))
            if anterior is None:
                return
            dist = ((anterior[0] - int(x)) ** 2 + (anterior[1] - int(y)) ** 2) ** 0.5
            self.backend.esperar(duracao_viagem(dist), self._cancelar)
        except Exception as exc:  # noqa: BLE001 - enfeite: nunca atrapalha a ação
            print(f"[CURSOR_EMILY] {exc}")

    def _pulsar_cursor(self) -> None:
        if self._overlay is not None:
            try:
                self._overlay.clicar()
            except Exception:  # noqa: BLE001
                pass

    def _clicar_com_verificacao(
        self,
        decisao: dict,
        x: int,
        y: int,
        *,
        botao: str = "left",
        cliques: int = 1,
    ) -> tuple[bool, str]:
        """Aponta, observa novamente e só então libera o clique real."""
        destrutiva = self._eh_acao_destrutiva(decisao)
        if (self.verificar_cliques or destrutiva) and not self._tem_offsets_finos(decisao):
            return False, (
                "clique recusado: faltam offset_x e offset_y para apontar o centro "
                "exato do elemento"
            )
        autorizado, detalhe = self._autorizar_acao_destrutiva(decisao)
        if not autorizado:
            return False, detalhe
        # O fluxo de voz pausa a sessão antes de encaminhar a resposta do usuário.
        # Mesmo autorizada, a ação não pode se aproveitar da corrida entre
        # enviar_mensagem() e retomar(): nenhum movimento ocorre enquanto pausada.
        if not self._aguardar_retomada():
            return False, "cancelada antes de executar a ação destrutiva autorizada"
        # Posição vinda da acessibilidade é exata: dispensa o zoom de conferência,
        # exceto em ação destrutiva, que sempre é conferida visualmente.
        posicao_exata = bool(decisao.get("_posicao_exata")) and not destrutiva
        elemento = decisao.get("_elemento")
        if elemento is not None and getattr(elemento, "nativo", None) is not None and not destrutiva:
            tipo = str(decisao.get("acao") or "").strip().lower()
            try:
                if (ACAO_SEMANTICA and botao == "left" and cliques == 1
                        and tipo in {"clicar", "clicar_celula", "clicar_tarefa"}):
                    self._mostrar_cursor_em(x, y)
                    meio = acionar_elemento(elemento)
                    if meio:
                        self._pulsar_cursor()
                        self._historico.append(
                            f"AÇÃO pelo UI Automation ({meio}) em {decisao.get('_alvo_rotulo', '')}, sem mover o mouse"
                        )
                        return True, ""
                else:
                    # O mouse vai até a posição lida; antes, confira se ela ainda vale.
                    from percepcao_ui import conferir_elemento
                    conferir_elemento(elemento)
            except ElementoVencido as exc:
                return False, f"{exc}; capture a tela de novo e escolha o número na lista nova"
            except Exception as exc:  # noqa: BLE001
                # A ação pode ter acontecido ou não. Repetir pelo mouse arriscaria
                # clicar duas vezes; a próxima captura mostra o que houve.
                print(f"[AGENTE_UI] ação pelo UI Automation falhou: {exc}")
                return False, (
                    f"o UI Automation falhou ao acionar o elemento ({type(exc).__name__}); "
                    "o resultado é incerto: olhe a próxima captura antes de repetir"
                )
        if not self.verificar_cliques or posicao_exata:
            self._mostrar_cursor_em(x, y)
            self.backend.mover(x, y, 0.2)
            self.backend.clicar(x, y, botao=botao, cliques=cliques)
            self._pulsar_cursor()
            if posicao_exata:
                self._historico.append(f"CLIQUE pela acessibilidade em {decisao.get('_alvo_rotulo', '')}")
            return True, ""

        descricao = str(decisao.get("descricao") or "elemento solicitado").strip()
        alvo_x, alvo_y = int(x), int(y)
        geometria_original = self.backend.geometria()
        for tentativa in range(1, 3):
            self._mostrar_cursor_em(alvo_x, alvo_y)
            self.backend.mover(alvo_x, alvo_y, 0.25)
            if not self.backend.esperar(0.18, self._cancelar):
                return False, "cancelada antes da verificação visual do clique"
            with self._medir("captura_verificacao"):
                imagens = self.backend.capturar_tela_para_verificacao(alvo_x, alvo_y)
            if self.backend.geometria() != geometria_original:
                return False, "monitor ou resolução mudou durante a verificação; clique cancelado"
            instrucao = (
                f"VERIFICAÇÃO DE CLIQUE {tentativa}/2: o cursor e o marcador magenta "
                f"estão no ponto proposto para '{descricao}'. A primeira imagem é a "
                "tela geral e a segunda é um zoom do alvo. Confirme somente se o centro "
                "do marcador estiver dentro do elemento descrito."
            )
            self._historico.append(instrucao)
            self._mudar_estado("verificando", f"Conferindo o alvo: {descricao}")
            verificacao = self._decidir(imagens)
            if self._cancelar.is_set():
                return False, "cancelada durante a verificação visual do clique"
            if not verificacao:
                return False, "modelo não devolveu confirmação visual válida"

            tipo_verificacao = str(verificacao.get("acao") or "").strip().lower()
            if tipo_verificacao == "confirmar_clique":
                confere = verificacao.get("alvo_confere") is True
                try:
                    confianca = float(verificacao.get("confianca", 0))
                except (TypeError, ValueError):
                    confianca = 0.0
                if not confere or confianca < 0.75:
                    return False, (
                        f"modelo não confirmou o alvo com segurança "
                        f"(confiança {confianca:.2f})"
                    )
                if self.backend.geometria() != geometria_original:
                    return False, "monitor ou resolução mudou antes do clique; clique cancelado"
                self.backend.clicar(alvo_x, alvo_y, botao=botao, cliques=cliques)
                self._pulsar_cursor()
                self._historico.append(
                    f"ALVO CONFIRMADO visualmente para '{descricao}' "
                    f"(confiança {confianca:.2f})."
                )
                return True, ""

            if tipo_verificacao in {"clicar", "clicar_celula", "clicar_direito", "duplo_clique"}:
                if not self._tem_offsets_finos(verificacao):
                    return False, "relocalização recusada: offsets finos ausentes"
                novo_x, novo_y = self._coordenadas(verificacao)
                if novo_x is None or novo_y is None:
                    return False, "relocalização visual devolveu coordenadas inválidas"
                alvo_x, alvo_y = novo_x, novo_y
                self._historico.append(
                    f"RELOCALIZAÇÃO: o primeiro ponto não cobria '{descricao}'; "
                    "uma nova posição será verificada antes do clique."
                )
                continue

            if tipo_verificacao == "ajustar_clique_zoom":
                try:
                    novo_x, novo_y = self.backend.coordenada_no_zoom(
                        float(verificacao["zoom_x"]), float(verificacao["zoom_y"]),
                    )
                except (KeyError, TypeError, ValueError, ErroBackendDesktop) as exc:
                    return False, f"ajuste pelo zoom inválido: {exc}"
                alvo_x, alvo_y = novo_x, novo_y
                self._historico.append(
                    f"AJUSTE PELO ZOOM: centro de '{descricao}' relocalizado; "
                    "verificando novamente antes do clique."
                )
                continue

            motivo = str(verificacao.get("mensagem") or verificacao.get("descricao") or "")
            return False, f"alvo visual não confirmado{': ' + motivo if motivo else ''}"

        return False, "alvo não confirmado após a relocalização; clique cancelado"

    def _executar_acao(self, decisao: dict) -> tuple[bool, str]:
        tipo = str(decisao.get("acao") or "").strip().lower()
        texto = str(decisao.get("texto") or "")
        if tipo in ACOES_COM_ALVO:
            ok_alvo, detalhe_alvo = self._resolver_alvo(decisao)
            if not ok_alvo:
                return False, detalhe_alvo
        x, y = self._coordenadas(decisao)
        if x is not None and y is not None and "_alvo_caixa" not in decisao:
            decisao["_alvo_caixa"] = (x, y, 1, 1)
        precisa_xy = {"clicar", "clicar_celula", "clicar_tarefa", "clicar_direito",
                      "duplo_clique", "mover_mouse"}
        if tipo in precisa_xy and (x is None or y is None):
            return False, "coordenadas ausentes ou inválidas"
        try:
            if self._foco_pendente and tipo in {"digitar", "digitar_unicode", "pressionar", "apagar_tudo", "atalho"}:
                if x is not None and y is not None:
                    ok, detalhe = self._clicar_com_verificacao(decisao, x, y)
                    if not ok:
                        return False, detalhe
                    self._foco_pendente = False
                else:
                    return False, "Foco anterior não confirmado. Localize/clique na janela pretendida ou ative-a antes de enviar teclado; não envie atalhos para outra janela."
            if tipo in {"clicar", "clicar_celula"}:
                resultado = self._clicar_com_verificacao(decisao, x, y)
                if resultado[0]:
                    self._foco_pendente = False
                return resultado
            elif tipo == "clicar_direito":
                return self._clicar_com_verificacao(decisao, x, y, botao="right")
            elif tipo == "duplo_clique":
                return self._clicar_com_verificacao(decisao, x, y, cliques=2)
            elif tipo == "mover_mouse":
                self._mostrar_cursor_em(x, y)
                self.backend.mover(x, y, 0.3)
            elif tipo == "definir_valor":
                elemento = decisao.get("_elemento")
                if elemento is None or getattr(elemento, "nativo", None) is None:
                    return False, ("definir_valor precisa de um 'elemento' da lista marcada que aceite "
                                   "valor; para outros campos, clique e use digitar")
                if self._eh_acao_destrutiva(decisao):
                    autorizado, detalhe = self._autorizar_acao_destrutiva(decisao)
                    if not autorizado:
                        return False, detalhe
                    if not self._aguardar_retomada():
                        return False, "cancelada antes de executar a ação destrutiva autorizada"
                try:
                    self._mostrar_cursor_em(x, y)
                    if not definir_valor_elemento(elemento, texto):
                        return False, (f"o elemento [{elemento.numero}] não aceita valor direto; "
                                       "clique nele e use digitar")
                except ElementoVencido as exc:
                    return False, f"{exc}; capture a tela de novo e escolha o número na lista nova"
                self._historico.append(
                    f"VALOR trocado pelo UI Automation em {decisao.get('_alvo_rotulo', '')}"
                )
                self._foco_pendente = False
            elif tipo == "digitar" or tipo == "digitar_unicode":
                if x is not None and y is not None:
                    ok, detalhe = self._clicar_com_verificacao(decisao, x, y)
                    if not ok:
                        return False, detalhe
                self.backend.digitar(texto, 0.04)
            elif tipo == "pressionar":
                self.backend.pressionar(texto, int(decisao.get("vezes", 1)))
            elif tipo == "apagar_tudo":
                self.backend.atalho(("ctrl", "a"))
                self.backend.pressionar("backspace")
            elif tipo == "atalho":
                teclas = tuple(t.strip() for t in texto.split("+") if t.strip())
                if not teclas:
                    return False, "atalho vazio"
                if tuple(t.lower() for t in teclas) == ("alt", "tab"):
                    if self._trocas_janela >= MAX_TROCAS_JANELA:
                        return False, (
                            "limite de alternâncias de janela atingido; use ativar_janela, "
                            "clicar_tarefa ou clique diretamente no aplicativo já visível"
                        )
                    self._trocas_janela += 1
                self.backend.atalho(teclas)
            elif tipo == "rolar":
                direcao = str(decisao.get("direcao") or "baixo").lower()
                quantidade = 15 if direcao == "cima" else -15
                if x is not None and y is not None:
                    self._mostrar_cursor_em(x, y)
                    self.backend.rolar_em(x, y, quantidade)
                else:
                    self.backend.rolar(quantidade)
            elif tipo == "esperar":
                ok = self.backend.esperar(float(decisao.get("tempo", 1.5)), self._cancelar)
                return ok, "cancelada durante a espera" if not ok else ""
            elif tipo == "trocar_janela":
                if self._trocas_janela >= MAX_TROCAS_JANELA:
                    return False, (
                        "limite de alternâncias de janela atingido; use ativar_janela, "
                        "clicar_tarefa ou clique diretamente no aplicativo já visível"
                    )
                self._trocas_janela += 1
                self.backend.atalho(("alt", "tab"))
            elif tipo in {"minimizar", "maximizar"}:
                self.backend.atalho(("win", "down" if tipo == "minimizar" else "up"))
            elif tipo in {"ativar_janela", "abrir_app"} and self._usa_janelas_windows():
                # Windows: catálogo do menu Iniciar + janela trazida para a frente.
                nome = self._nome_app_decidido(texto or str(decisao.get("descricao") or ""))
                import janelas_windows
                if tipo == "ativar_janela":
                    achadas = janelas_windows.janelas_do_app(nome)
                    if not achadas:
                        self._foco_pendente = True
                        return False, (f"não há janela aberta de '{nome}'. Use abrir_app para abrir, "
                                       "ou listar_apps para ver os nomes exatos")
                    resultado = janelas_windows.ResultadoAbrir(
                        janelas_windows.trazer_para_frente(achadas[0].hwnd), "", achadas[0])
                    resultado.mensagem = (f"'{achadas[0].titulo}' veio para a frente" if resultado.ok else
                                          f"'{achadas[0].titulo}' existe, mas não veio para a frente")
                else:
                    chave = nome.casefold().strip()
                    if chave in self._apps_lancados and not janelas_windows.janelas_do_app(nome):
                        return False, (f"'{nome}' já foi aberto nesta tarefa e nenhuma janela apareceu; "
                                       "olhe a tela antes de pedir de novo")
                    self._mudar_estado("executando", f"Abrindo {nome}")
                    resultado = janelas_windows.abrir_ou_focar(nome, cancelar=self._cancelar)
                    self._apps_lancados.add(chave)
                if not resultado.ok:
                    self._foco_pendente = True
                    return False, resultado.mensagem
                self._definir_alvo(resultado.janela)
                self._foco_pendente = False
                self._historico.append(f"JANELA ALVO: {resultado.mensagem}")
            elif tipo == "listar_apps":
                if not self._usa_janelas_windows():
                    return False, "listar_apps só existe no Windows"
                import janelas_windows
                self._resultados_ferramentas.append(
                    "listar_apps: " + janelas_windows.listar_apps_texto(texto)[:3000])
            elif tipo == "ativar_janela":
                nome = self._nome_app_decidido(texto or str(decisao.get("descricao") or ""))
                if not self.backend.ativar_janela(nome):
                    self._foco_pendente = True
                    return False, f"Não confirmei o foco da janela '{nome}'. Não abri outra janela. Use a captura para localizar/clicar na janela existente antes de digitar."
                self._foco_pendente = False
            elif tipo == "abrir_app":
                nome = self._nome_app_decidido(texto)
                if not self.backend.ativar_janela(nome):
                    chave = nome.casefold().strip()
                    if chave in self._apps_lancados:
                        return False, f"'{nome}' já recebeu um pedido de abertura nesta tarefa. Não abri outra janela; verifique a tela e clique na existente."
                    if not self.backend.abrir_app(nome):
                        return False, f"não consegui abrir '{nome}'"
                    self._apps_lancados.add(chave)
                    self._foco_pendente = True
                else:
                    self._foco_pendente = False
            elif tipo == "clicar_tarefa":
                # A ação aponta para um ícone que o modelo viu na captura.
                # Tentar abrir_app antes fazia o clique nunca acontecer quando
                # o launcher aceitava o pedido, mesmo sem trazer a janela.
                resultado = self._clicar_com_verificacao(decisao, x, y)
                if resultado[0]:
                    self._foco_pendente = False
                return resultado
            elif tipo == "usar_monitor":
                try:
                    numero = int(decisao.get("numero") or texto)
                except (TypeError, ValueError):
                    return False, "informe numero (1 = monitor principal, 2 = o segundo)"
                info = self.backend.fixar_monitor(numero)
                self._registrar(f"MONITOR FIXADO: capturas e cliques agora só no monitor {info['numero']} "
                                f"({info.get('nome', '')}); a grade A0-J9 cobre só ele.")
            elif tipo == "confirmar_clique":
                return False, "confirmar_clique só é válido durante a verificação de um alvo pendente"
            elif tipo == "ferramenta":
                return self._executar_ferramenta(decisao)
            else:
                return False, f"ação desconhecida: {tipo}"
            return True, ""
        except ErroBackendDesktop as exc:
            return False, str(exc)
        except Exception as exc:  # noqa: BLE001
            return False, f"{type(exc).__name__}: {exc}"

    def _executar_sequencia(self, decisao: dict) -> tuple[bool, str]:
        """Executa vários passos decididos sobre a mesma captura, sem nova decisão entre eles.

        Para no primeiro que falhar ou se a tela mudar de um jeito inesperado
        (janela trocada, diálogo aberto). Os passos seguintes não rodam: os
        números e as posições deles valiam para a tela antiga.
        """
        passos = decisao.get("passos")
        if not isinstance(passos, list) or not passos:
            return False, "sequencia precisa de 'passos': uma lista de ações"
        if len(passos) > MAX_PASSOS_SEQUENCIA:
            return False, (f"sequencia aceita no máximo {MAX_PASSOS_SEQUENCIA} passos; "
                           "divida em partes")
        for indice, passo in enumerate(passos, start=1):
            if not isinstance(passo, dict):
                return False, f"passo {indice} da sequência não é um objeto"
            tipo = str(passo.get("acao") or "").strip().lower()
            if tipo not in ACOES_EM_SEQUENCIA:
                return False, (f"'{tipo or '?'}' não pode ir numa sequência; faça essa ação "
                               "sozinha num passo próprio")
            if passo.get("destrutiva") or self._eh_acao_destrutiva(passo):
                return False, "ação destrutiva não pode ir numa sequência; faça-a sozinha"
            # Clique em célula ou "alvo" precisa da conferência por zoom, que chama
            # o modelo de novo. Na sequência só entra clique com posição exata.
            if tipo in {"clicar", "clicar_celula", "duplo_clique", "clicar_direito", "definir_valor"} \
                    and passo.get("elemento") in (None, ""):
                return False, (f"na sequência, '{tipo}' precisa de 'elemento' (número marcado); "
                               "para célula ou alvo descrito, faça o clique num passo próprio")
        janela_antes = self._janela_em_foco()
        feitos: list[str] = []
        for indice, original in enumerate(passos, start=1):
            if self._cancelar.is_set() or not self._aguardar_retomada():
                return False, "cancelada no meio da sequência"
            passo = dict(original)
            rotulo = str(passo.get("descricao") or passo.get("acao"))
            sucesso, detalhe = self._executar_acao(passo)
            if passo.get("_alvo_caixa"):
                decisao["_alvo_caixa"] = passo["_alvo_caixa"]
                decisao["_alvo_rotulo"] = passo.get("_alvo_rotulo", "")
            if not sucesso:
                feitos_txt = "; ".join(feitos) or "nenhum"
                return False, (f"a sequência parou no passo {indice}/{len(passos)} ({rotulo}): "
                               f"{detalhe}. Feitos: {feitos_txt}. Olhe a tela nova antes de seguir")
            feitos.append(rotulo)
            if indice == len(passos):
                break
            if not self.backend.esperar(PAUSA_ENTRE_PASSOS_SEQUENCIA, self._cancelar):
                return False, "cancelada no meio da sequência"
            janela_agora = self._janela_em_foco()
            if janela_antes and janela_agora and janela_agora != janela_antes:
                restantes = len(passos) - indice
                return True, (f"sequência interrompida depois do passo {indice}: outra janela "
                              f"ficou em primeiro plano. {restantes} passo(s) não foram feitos; "
                              "olhe a tela nova e decida de novo")
        self._registrar(f"SEQUÊNCIA de {len(passos)} passos feita sem nova captura: "
                        + "; ".join(feitos))
        return True, ""

    @staticmethod
    def _janela_em_foco() -> int:
        """Janela em primeiro plano no Windows (0 em outro sistema ou se falhar)."""
        if os.name != "nt":
            return 0
        try:
            import ctypes
            return int(ctypes.windll.user32.GetForegroundWindow() or 0)
        except Exception:  # noqa: BLE001
            return 0

    def _perguntar_vitor(self, pergunta: str, tipo: str = "duvida", *, opcoes=None,
                         recomendar_primeira=False) -> tuple[bool, str]:
        with self._lock:
            self._pergunta_descricao = pergunta
            self._pergunta_resposta = ""
            self._pergunta_evento.clear()
        self._iniciar_espera()
        try:
            self._mudar_estado("aguardando_confirmacao", pergunta)
            self._falar(pergunta)
            pergunta = f"{self.ROTULO_PERGUNTA}: {pergunta}"
            def externa():
                return self._pergunta_resposta if self._pergunta_evento.is_set() else None
            import interface_web
            extras = {"opcoes": opcoes, "recomendar_primeira": recomendar_primeira} if opcoes else {}
            resposta = interface_web.perguntar_usuario_tarefa(
                pergunta, tipo, cancelar=self._cancelar, resposta_externa=externa, **extras)
            if resposta.startswith("Não consegui abrir a pergunta"):
                # O celular envia a resposta ao mesmo agente pela ponte.
                limite = time.monotonic() + 600
                while not self._pergunta_evento.wait(.1):
                    if self._cancelar.is_set():
                        return False, "Pergunta cancelada"
                    if time.monotonic() >= limite:
                        return False, "Não recebi resposta; não vou presumir autorização."
                resposta = self._pergunta_resposta
            if self._cancelar.is_set() or resposta.startswith(("O Vitor não respondeu", "Pergunta cancelada")):
                return False, resposta
            return bool(resposta.strip()), resposta
        finally:
            with self._lock:
                self._pergunta_descricao = ""
            self._terminar_espera()
            if not self._cancelar.is_set() and self._executar.is_set():
                self._mudar_estado("rodando", "Continuando com sua resposta")

    def _executar_ferramenta(self, decisao: dict) -> tuple[bool, str]:
        nome = str(decisao.get("ferramenta") or decisao.get("nome") or "").strip()
        argumentos = decisao.get("argumentos") or {}
        if not nome or not isinstance(argumentos, dict):
            return False, "nome/argumentos de ferramenta inválidos"
        if nome == "abrir_app":
            return self._executar_acao({"acao": "abrir_app", "texto": str(argumentos.get("nome") or "")})
        import ferramentas
        from agente_ui_catalogo import EXCLUIDAS
        if nome in EXCLUIDAS:
            return False, "Já existe uma sessão visual ativa; use as ferramentas dentro desta tarefa."
        self._iniciar_espera()
        try:
            if nome in {"abrir_ferramentas", "buscar_ferramentas"}:
                from agente_ui_catalogo import mesa
                dominio = str(argumentos.get("dominio") or "").strip().lower()
                if nome == "abrir_ferramentas" or dominio:
                    if dominio not in ferramentas.GRUPOS_SOB_DEMANDA:
                        return False, "Domínio desconhecido; use um domínio do catálogo."
                    self._dominios_ferramentas.add(dominio)
                    ferramentas.esquemas(grupos=[dominio])
                    ok, texto = True, "Ferramentas carregadas: " + dominio + ". Use os novos parâmetros do catálogo."
                else:
                    m = mesa(self._dominios_ferramentas, self._ferramentas_abertas)
                    texto = m.tratar(nome, argumentos)
                    self._ferramentas_abertas[:] = m.abertas
                    ok = bool(m.abertas) or "disponíveis" in texto
            elif nome in {"perguntar_usuario_tarefa", "code_perguntar"}:
                pergunta = str(argumentos.get("pergunta") or "").strip()
                opcoes = argumentos.get("opcoes")
                if not pergunta and argumentos.get("perguntas"):
                    # Formato de várias perguntas: o agente visual mostra a
                    # primeira com as opções dela (o celular só tem uma).
                    import perguntas_cartao
                    lista = perguntas_cartao.normalizar(perguntas=argumentos.get("perguntas"))
                    if lista:
                        pergunta = perguntas_cartao.texto_para_celular(lista)
                        if len(lista) == 1:
                            opcoes = [o["rotulo"] for o in lista[0]["opcoes"]]
                if not pergunta:
                    return False, "Pergunta vazia"
                extras = {"opcoes": opcoes, "recomendar_primeira": bool(argumentos.get("recomendar_primeira"))} if opcoes else {}
                ok, texto = self._perguntar_vitor(pergunta, str(argumentos.get("tipo") or "duvida"), **extras)
                texto = "Resposta do usuário: " + texto if ok else texto
            else:
                from agente_ui_catalogo import mesa
                m = mesa(self._dominios_ferramentas, self._ferramentas_abertas)
                if not m.tem(nome) and m.permite(nome):
                    # Chamada pelo nome de uma ferramenta permitida fora do
                    # núcleo: entra no catálogo das próximas decisões.
                    m.abrir([nome])
                    self._ferramentas_abertas[:] = m.abertas
                f = ferramentas.CATALOGO.get(nome)
                ja_aprovado = False
                if f and f.destrutiva:
                    autorizado, motivo = self._autorizar_acao_destrutiva({
                        "destrutiva": True, "descricao": f"{nome}: {json.dumps(argumentos, ensure_ascii=False)}"})
                    if not autorizado:
                        return False, motivo
                    # Já confirmado em voz: as permissões não perguntam de novo.
                    ja_aprovado = True
                args = dict(argumentos)
                if nome == "executar_terminal":
                    # Só o executor pode ligar confirmação depois da resposta
                    # humana. Nunca confiar nessa flag vinda do modelo.
                    args.pop("autorizacao_direta", None)
                    args["confirmado"] = False
                # Permissões (permissoes.py) perguntam pela confirmação de voz
                # do próprio agente: terminal fora das regras, arquivo fora das
                # pastas liberadas, corte da tomada do PC.
                resultado = ferramentas.executar_estruturado(
                    nome, args, contexto={"pedido_explicito": True, "dono_confirmado": True,
                                        "aprovar": self._aprovar_permissao,
                                        "ja_aprovado": ja_aprovado,
                                        **({"cancelar_terminal_evento": self._cancelar} if nome == "executar_terminal" else {})})
                ok, texto = bool(resultado.ok), str(resultado.texto or resultado.erro or "")
            # Guardar o conteúdo, não apenas "OK". Ele pode conter o caminho,
            # fontes da pesquisa, dependências ou instruções de continuação.
            # Cada resultado volta em toda decisão seguinte junto da captura:
            # teto menor que o do chat, mesmo corte de começo e fim.
            import saida_ferramentas
            texto = saida_ferramentas.limitar_resultado(texto, 1500)
            self._resultados_ferramentas.append(
                f"RESULTADO DA FERRAMENTA {nome} ({'OK' if ok else 'FALHA'}):\n{texto}")
            self._registrar(f"FERRAMENTA {nome}: {texto[:1600]}")
            return ok, texto
        finally:
            self._terminar_espera()


# ═════════════════════════════════════════════════════════════════
# API PÚBLICA LEGADA
# ═════════════════════════════════════════════════════════════════

_lock_global = threading.RLock()
_sessao_atual: SessaoAgenteUI = SessaoAgenteUI()
_ouvintes_globais: list[OuvinteEstado] = []
_callback_falar_global: Optional[Callable[[str], None]] = None


def _nova_sessao(callback_falar=None, backend: Optional[BackendDesktop] = None,
                 decisor: Optional[DecisorUI] = None) -> SessaoAgenteUI:
    sessao = SessaoAgenteUI(
        backend=backend,
        decisor=decisor,
        callback_falar=callback_falar or _callback_falar_global,
    )
    for callback in _ouvintes_globais:
        sessao.adicionar_ouvinte(callback)
    return sessao


def definir_sessao_agente_ui(sessao: SessaoAgenteUI) -> None:
    """Injeção explícita para testes e integrações avançadas."""
    global _sessao_atual
    with _lock_global:
        _sessao_atual = sessao
        for callback in _ouvintes_globais:
            sessao.adicionar_ouvinte(callback)


def definir_callback_falar(callback: Optional[Callable[[str], None]]) -> None:
    """Define a fala padrão das próximas sessões e atualiza a sessão atual."""
    global _callback_falar_global
    with _lock_global:
        _callback_falar_global = callback
        _sessao_atual.callback_falar = callback


def sessao_agente_ui() -> SessaoAgenteUI:
    with _lock_global:
        return _sessao_atual


def iniciar_agente_ui(objetivo: str, callback_falar=None, *, action_id: str = "") -> str:
    global _sessao_atual
    objetivo = (objetivo or "").strip()
    if not objetivo:
        return "Me diz o que você quer que eu faça na tela, Vitor!"
    with _lock_global:
        if _sessao_atual.retrato()["ativo"]:
            return "Já tô fazendo outra coisa na tela, Vitor! Me fala pra parar primeiro."
        _sessao_atual = _nova_sessao(callback_falar=callback_falar)
        iniciou = _sessao_atual.iniciar(objetivo, em_thread=True, action_id=action_id)
        if not iniciou:
            erro = _sessao_atual.retrato().get("erro") or "automação de desktop indisponível"
            return f"Não consigo controlar a tela agora: {erro}"
    try:
        import modelo
        modelo.registrar_acao_no_historico(f"Iniciou agente de UI com objetivo: {objetivo}")
        # O recibo da ponte não pode aguardar outra inferência após iniciar os cliques.
        if action_id:
            return "Pedido recebido pelo agente visual; acompanhe o estado para saber o resultado."
        return modelo.gerar_frase_acao("agente_ui_iniciando", objetivo) or "Vou fazer isso na tela!"
    except Exception:
        return "Vou fazer isso na tela!"


def pausar_agente_ui() -> str:
    return ("Pausei! Me fala 'continua o que tava fazendo na tela' quando quiser."
            if sessao_agente_ui().pausar()
            else "Não tô rodando ou já tô pausada, Vitor!")


def retomar_agente_ui() -> str:
    return ("Continuando!" if sessao_agente_ui().retomar()
            else "Não tem nada pausado agora, Vitor!")


def continuar_agente_ui() -> str:
    return retomar_agente_ui()


def parar_agente_ui() -> str:
    return ("Parando o que eu tava fazendo na tela!" if sessao_agente_ui().cancelar()
            else "Não tô fazendo nada na tela agora, Vitor!")


def estado_agente_ui(miniaturas: bool = True) -> dict[str, Any]:
    return sessao_agente_ui().retrato(miniaturas=miniaturas)


def status_agente_ui() -> str:
    estado = estado_agente_ui()
    if not estado["ativo"]:
        return "Agente de UI: parado"
    rotulo = "pausado" if estado["estado"] == "pausado" else "rodando"
    return f"Agente de UI {rotulo}: {estado['objetivo']}"


def enviar_mensagem_ao_vivo(mensagem: str) -> bool:
    return sessao_agente_ui().enviar_mensagem(mensagem)


def adicionar_ouvinte_agente_ui(callback: OuvinteEstado) -> None:
    with _lock_global:
        if callback not in _ouvintes_globais:
            _ouvintes_globais.append(callback)
        _sessao_atual.adicionar_ouvinte(callback)


def remover_ouvinte_agente_ui(callback: OuvinteEstado) -> None:
    with _lock_global:
        if callback in _ouvintes_globais:
            _ouvintes_globais.remove(callback)
        _sessao_atual.remover_ouvinte(callback)


__all__ = [
    "EstadoAgenteUI", "SessaoAgenteUI", "adicionar_ouvinte_agente_ui",
    "continuar_agente_ui", "definir_callback_falar", "definir_sessao_agente_ui",
    "enviar_mensagem_ao_vivo",
    "estado_agente_ui", "iniciar_agente_ui", "parar_agente_ui", "pausar_agente_ui",
    "remover_ouvinte_agente_ui", "retomar_agente_ui", "sessao_agente_ui",
    "status_agente_ui",
]
