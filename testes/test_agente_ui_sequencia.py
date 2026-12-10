"""Sequência: vários passos sobre a mesma captura, uma decisão do modelo só."""

from __future__ import annotations

import base64
import sys
from io import BytesIO
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402
import percepcao_ui  # noqa: E402

GEOMETRIA = {"left": 0, "top": 0, "width": 1280, "height": 720}

ITENS = [
    {"papel": "campo", "nome": "Nome", "x": 100, "y": 100, "largura": 200, "altura": 30},
    {"papel": "campo", "nome": "Email", "x": 100, "y": 150, "largura": 200, "altura": 30},
    {"papel": "botão", "nome": "Enviar", "x": 100, "y": 200, "largura": 80, "altura": 30},
]


def _png(cor=(40, 40, 40)) -> str:
    from PIL import Image
    buf = BytesIO()
    Image.new("RGB", (1280, 720), cor).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class LeitorFalso:
    def ler(self, geometria):
        return [dict(i) for i in ITENS]


class Decisor:
    aceita_percepcao = True

    def __init__(self, respostas):
        self.respostas = list(respostas)
        self.chamadas = 0

    def __call__(self, imagem, objetivo, historico, contexto, fixo, **extras):
        self.chamadas += 1
        return self.respostas.pop(0) if self.respostas else {"acao": "concluido", "mensagem": "ok"}


@pytest.fixture(autouse=True)
def _sem_contexto(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")


def _sessao(decisor, **kw):
    backend = desktop_backend.BackendDesktopFalso(capturas=[_png(), _png((60, 60, 60))], geometria=GEOMETRIA)
    sessao = agente_ui.SessaoAgenteUI(
        backend=backend, decisor=decisor,
        percepcao=percepcao_ui.PercepcaoUI(leitor=LeitorFalso(), usar_ocr=False),
        localizador=lambda *a: None, intervalo_passos=0, timeout_total=30,
        timeout_sem_progresso=30, verificar_resultado=False, renovar_limites=False, **kw,
    )
    return sessao, backend


def _formulario():
    return {"acao": "sequencia", "descricao": "preencher e enviar", "passos": [
        {"acao": "clicar", "elemento": 1, "descricao": "campo Nome"},
        {"acao": "digitar", "texto": "Vitor"},
        {"acao": "clicar", "elemento": 2, "descricao": "campo Email"},
        {"acao": "digitar", "texto": "v@x.com"},
        {"acao": "clicar", "elemento": 3, "descricao": "Enviar"},
    ]}


def test_sequencia_faz_todos_os_passos_com_uma_decisao_so():
    decisor = Decisor([_formulario()])
    sessao, backend = _sessao(decisor, verificar_cliques=True)

    assert sessao.iniciar("form", em_thread=False)

    cliques = [a[1] for a in backend.acoes if a[0] == "clicar"]
    textos = [a[1][0] for a in backend.acoes if a[0] == "digitar"]
    assert cliques == [(200, 115), (200, 165), (140, 215)]
    assert textos == ["Vitor", "v@x.com"]
    # Uma decisão para a sequência e outra para concluir; nenhuma verificação por zoom.
    assert decisor.chamadas == 2
    assert not any(a[0] == "capturar_verificacao" for a in backend.acoes)
    assert sessao.retrato()["passos"][0]["resultado"] == "ok"
    assert any("SEQUÊNCIA de 5 passos" in h for h in sessao.retrato()["historico"])


def test_sequencia_para_no_primeiro_erro_e_conta_o_que_fez():
    sequencia = {"acao": "sequencia", "passos": [
        {"acao": "clicar", "elemento": 1},
        {"acao": "clicar", "elemento": 42, "descricao": "fantasma"},
        {"acao": "clicar", "elemento": 3},
    ]}
    sessao, backend = _sessao(Decisor([sequencia]))

    sessao.iniciar("x", em_thread=False)

    assert [a[1] for a in backend.acoes if a[0] == "clicar"] == [(200, 115)]
    detalhe = sessao.retrato()["passos"][0]["detalhe"]
    assert "passo 2/3" in detalhe and "fantasma" in detalhe


@pytest.mark.parametrize("passo, trecho", [
    ({"acao": "abrir_app", "texto": "steam"}, "não pode ir numa sequência"),
    ({"acao": "ferramenta", "ferramenta": "x"}, "não pode ir numa sequência"),
    ({"acao": "clicar", "elemento": 3, "destrutiva": True}, "destrutiva"),
    ({"acao": "clicar", "celula": "B2", "offset_x": 50, "offset_y": 50}, "precisa de 'elemento'"),
    ({"acao": "clicar", "alvo": "engrenagem"}, "precisa de 'elemento'"),
])
def test_sequencia_recusa_passos_arriscados_sem_fazer_nada(passo, trecho):
    sequencia = {"acao": "sequencia", "passos": [{"acao": "clicar", "elemento": 1}, passo]}
    sessao, backend = _sessao(Decisor([sequencia]))

    sessao.iniciar("x", em_thread=False)

    assert not any(a[0] == "clicar" for a in backend.acoes)
    assert trecho in sessao.retrato()["passos"][0]["detalhe"]


def test_sequencia_longa_demais_e_recusada():
    passos = [{"acao": "pressionar", "texto": "tab"}] * (agente_ui.MAX_PASSOS_SEQUENCIA + 1)
    sessao, backend = _sessao(Decisor([{"acao": "sequencia", "passos": passos}]))
    sessao.iniciar("x", em_thread=False)
    assert not any(a[0] == "pressionar" for a in backend.acoes)
    assert "no máximo" in sessao.retrato()["passos"][0]["detalhe"]


def test_sequencia_interrompe_quando_outra_janela_aparece(monkeypatch):
    janelas = iter([111, 111, 222, 222, 222])
    monkeypatch.setattr(agente_ui.SessaoAgenteUI, "_janela_em_foco", staticmethod(lambda: next(janelas)))
    sequencia = {"acao": "sequencia", "passos": [
        {"acao": "clicar", "elemento": 1}, {"acao": "clicar", "elemento": 2}, {"acao": "clicar", "elemento": 3},
    ]}
    sessao, backend = _sessao(Decisor([sequencia]))

    sessao.iniciar("x", em_thread=False)

    assert [a[1] for a in backend.acoes if a[0] == "clicar"] == [(200, 115), (200, 165)]
    assert "outra janela" in sessao.retrato()["passos"][0]["detalhe"]


def test_sequencia_vazia_falha():
    sessao, _ = _sessao(Decisor([{"acao": "sequencia", "passos": []}]))
    sessao.iniciar("x", em_thread=False)
    assert "precisa de 'passos'" in sessao.retrato()["passos"][0]["detalhe"]


def test_prompt_explica_a_sequencia(monkeypatch):
    import config_agente_visual
    import llm
    import modelo
    monkeypatch.setattr(config_agente_visual, "configuracao", lambda: {})
    enviados = []
    monkeypatch.setattr(llm, "chamar", lambda m, **k: enviados.append(m) or '{"acao":"concluido","mensagem":"ok"}')
    modelo.decidir_proxima_acao_ui("atual", "obj", [], elementos_texto='[1] botão "Salvar"')
    conteudo = enviados[0][0]["content"]
    assert '"sequencia"' in conteudo and '"passos"' in conteudo
