"""Clique por índice: o agente aciona o elemento pelo UI Automation e recusa índices vencidos."""

from __future__ import annotations

import base64
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402
import percepcao_ui  # noqa: E402

GEOMETRIA = {"left": 0, "top": 0, "width": 1280, "height": 720}


def _png(cor=(40, 40, 40)) -> str:
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (1280, 720), cor).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class Padrao:
    def __init__(self, registro, nome):
        self.registro, self.nome = registro, nome

    def QueryInterface(self, _interface):
        return self

    def Invoke(self):
        self.registro.append("Invoke")

    def Toggle(self):
        self.registro.append("Toggle")

    def Select(self):
        self.registro.append("Select")

    def Expand(self):
        self.registro.append("Expand")

    def Collapse(self):
        self.registro.append("Collapse")

    def SetValue(self, texto):
        self.registro.append(("SetValue", texto))


class NativoFalso:
    """Imita um IUIAutomationElement: posição atual, estado e padrões."""

    def __init__(self, caixa, padroes=(), habilitado=True, sumiu=False):
        self.caixa = caixa  # (x, y, largura, altura)
        self.padroes = set(padroes)
        self.habilitado = habilitado
        self.sumiu = sumiu
        self.registro: list = []

    @property
    def CurrentBoundingRectangle(self):
        if self.sumiu:
            raise OSError("UIA_E_ELEMENTNOTAVAILABLE")
        x, y, w, h = self.caixa
        return SimpleNamespace(left=x, top=y, right=x + w, bottom=y + h)

    @property
    def CurrentIsEnabled(self):
        return self.habilitado

    @property
    def CurrentIsOffscreen(self):
        return False

    def GetCurrentPattern(self, padrao_id):
        return Padrao(self.registro, padrao_id) if padrao_id in self.padroes else None


def _itens(nativo_salvar, nativo_busca=None, acoes_salvar=("invocar",)):
    return [
        {"papel": "botão", "nome": "Salvar", "x": 100, "y": 50, "largura": 80, "altura": 30,
         "acoes": list(acoes_salvar), "nativo": nativo_salvar},
        {"papel": "campo", "nome": "Pesquisar", "x": 400, "y": 50, "largura": 200, "altura": 30,
         "acoes": ["valor"], "valor": "antigo", "estados": ["focado"], "nativo": nativo_busca},
    ]


class LeitorFalso:
    def __init__(self, itens):
        self.itens = itens

    def ler(self, geometria):
        return [dict(i) for i in self.itens]


class Decisor:
    aceita_percepcao = True

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = []

    def __call__(self, imagem, objetivo, historico, contexto, fixo, **extras):
        self.chamadas.append({"historico": list(historico), **extras})
        return self.respostas.pop(0) if self.respostas else {"acao": "concluido", "mensagem": "ok"}


@pytest.fixture(autouse=True)
def _sem_contexto(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")


def _sessao(decisor, itens, **kw):
    backend = desktop_backend.BackendDesktopFalso(capturas=[_png(), _png((60, 60, 60))], geometria=GEOMETRIA)
    percepcao = percepcao_ui.PercepcaoUI(leitor=LeitorFalso(itens), usar_ocr=False)
    sessao = agente_ui.SessaoAgenteUI(
        backend=backend, decisor=decisor, percepcao=percepcao, localizador=lambda *a: None,
        intervalo_passos=0, timeout_total=30, timeout_sem_progresso=30,
        verificar_resultado=False, renovar_limites=False, **kw,
    )
    return sessao, backend


def _cliques(backend):
    return [a[1] for a in backend.acoes if a[0] == "clicar"]


def test_clique_por_numero_invoca_sem_mover_o_mouse():
    salvar = NativoFalso((100, 50, 80, 30), padroes={10000})
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "descricao": "Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar), verificar_cliques=True)

    assert sessao.iniciar("salvar", em_thread=False)

    assert salvar.registro == ["Invoke"]
    assert _cliques(backend) == []
    assert not any(a[0] == "mover" for a in backend.acoes)
    assert sessao.retrato()["passos"][0]["resultado"] == "ok"
    assert any("UI Automation (invocar)" in h for h in sessao.retrato()["historico"])


def test_elemento_que_mudou_de_lugar_e_recusado_sem_clicar():
    salvar = NativoFalso((100, 300, 80, 30), padroes={10000})  # andou 250 px
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "descricao": "Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar))

    sessao.iniciar("salvar", em_thread=False)

    assert salvar.registro == [] and _cliques(backend) == []
    passo = sessao.retrato()["passos"][0]
    assert passo["resultado"] == "falha" and "mudou de lugar" in passo["detalhe"]


def test_elemento_que_sumiu_e_recusado_sem_clicar():
    salvar = NativoFalso((100, 50, 80, 30), padroes={10000}, sumiu=True)
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "descricao": "Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar))

    sessao.iniciar("salvar", em_thread=False)

    assert _cliques(backend) == []
    assert "não existe mais" in sessao.retrato()["passos"][0]["detalhe"]


def test_sem_padrao_de_controle_cai_no_clique_pelo_mouse():
    salvar = NativoFalso((100, 50, 80, 30))
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "descricao": "Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar, acoes_salvar=()))

    sessao.iniciar("salvar", em_thread=False)

    assert _cliques(backend) == [(140, 65)]


def test_clique_direito_confere_mas_usa_o_mouse():
    salvar = NativoFalso((100, 50, 80, 30), padroes={10000})
    decisor = Decisor([{"acao": "clicar_direito", "elemento": 1, "descricao": "menu do Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar))

    sessao.iniciar("menu", em_thread=False)

    assert salvar.registro == []
    assert ("clicar", (140, 65), {"botao": "right", "cliques": 1}) in backend.acoes


def test_destrutiva_nunca_usa_o_atalho_semantico():
    salvar = NativoFalso((100, 50, 80, 30), padroes={10000})
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "destrutiva": True, "descricao": "apagar"}])
    sessao, backend = _sessao(decisor, _itens(salvar), verificar_cliques=True,
                              timeout_confirmacao_destrutiva=0.05)

    sessao.iniciar("apagar", em_thread=False)

    assert salvar.registro == [] and _cliques(backend) == []


def test_desligado_pela_variavel_volta_ao_mouse(monkeypatch):
    monkeypatch.setattr(agente_ui, "ACAO_SEMANTICA", False)
    salvar = NativoFalso((100, 50, 80, 30), padroes={10000})
    decisor = Decisor([{"acao": "clicar", "elemento": 1, "descricao": "Salvar"}])
    sessao, backend = _sessao(decisor, _itens(salvar))

    sessao.iniciar("salvar", em_thread=False)

    assert salvar.registro == [] and _cliques(backend) == [(140, 65)]


def test_definir_valor_troca_o_campo_sem_digitar():
    busca = NativoFalso((400, 50, 200, 30), padroes={10002})
    decisor = Decisor([{"acao": "definir_valor", "elemento": 2, "texto": "relatório final",
                        "descricao": "buscar"}])
    sessao, backend = _sessao(decisor, _itens(NativoFalso((100, 50, 80, 30)), busca))

    sessao.iniciar("buscar", em_thread=False)

    assert busca.registro == [("SetValue", "relatório final")]
    assert not any(a[0] == "digitar" for a in backend.acoes)
    assert sessao.retrato()["passos"][0]["resultado"] == "ok"


def test_definir_valor_sem_elemento_falha():
    decisor = Decisor([{"acao": "definir_valor", "texto": "x", "descricao": "?"}])
    sessao, _ = _sessao(decisor, _itens(NativoFalso((100, 50, 80, 30))))
    sessao.iniciar("x", em_thread=False)
    assert "precisa de um 'elemento'" in sessao.retrato()["passos"][0]["detalhe"]


def test_lista_para_o_modelo_mostra_estados_e_valor():
    decisor = Decisor([])
    sessao, _ = _sessao(decisor, _itens(NativoFalso((100, 50, 80, 30))))
    sessao.iniciar("x", em_thread=False)
    texto = decisor.chamadas[0]["elementos_texto"]
    assert '[2] campo "Pesquisar" [focado] valor="antigo"' in texto
    assert '[1] botão "Salvar"' in texto


def test_detalhes_uia_lidos_do_cache_e_senha_nao_vaza():
    valores = {30008: True, 30031: True, 30041: True, 30086: 1, 30043: True,
               30045: "segredo", 30046: False, 30028: True, 30070: 0}
    el = SimpleNamespace(GetCachedPropertyValue=lambda p: valores.get(p, False))
    detalhes = percepcao_ui.detalhes_uia(el)
    assert detalhes["estados"] == ["focado", "marcado", "recolhido"]
    assert detalhes["acoes"] == ["invocar", "alternar", "expandir", "valor"]
    assert detalhes["valor"] == "segredo"
    assert percepcao_ui.detalhes_uia(el, senha=True)["valor"] == ""


def test_elemento_serializa_sem_o_objeto_com():
    el = percepcao_ui.ElementoUI(1, "botão", "Ok", 0, 0, 10, 10, nativo=object())
    dados = el.como_dict()
    assert "nativo" not in dados and dados["nome"] == "Ok"


def test_expandir_recolhe_quando_ja_esta_expandido():
    nativo = NativoFalso((0, 0, 50, 20), padroes={10005})
    el = percepcao_ui.ElementoUI(1, "item", "Pasta", 0, 0, 50, 20, acoes=["expandir"],
                                 estados=["expandido"], nativo=nativo)
    assert percepcao_ui.acionar_elemento(el) == "recolher"
    assert nativo.registro == ["Collapse"]
