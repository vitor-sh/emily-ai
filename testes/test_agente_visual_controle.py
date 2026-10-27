"""Cartão de confirmação do agente visual, estado consultável e parada."""
import sys
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

import agente_ui  # noqa: E402
import desktop_backend  # noqa: E402


def _esperar(cond, timeout=3.0):
    limite = time.monotonic() + timeout
    while time.monotonic() < limite:
        if cond():
            return
        time.sleep(0.01)
    raise AssertionError("condição não atingida")


@pytest.fixture(autouse=True)
def _isolado(monkeypatch):
    monkeypatch.setattr(agente_ui, "_contexto_fixo_padrao", lambda: "")


def _sessao_destrutiva():
    backend = desktop_backend.BackendDesktopFalso()
    respostas = iter([
        {"acao": "clicar", "celula": "B3", "offset_x": 50, "offset_y": 50,
         "descricao": "Apagar a camada", "destrutiva": True},
        {"acao": "confirmar_clique", "alvo_confere": True, "confianca": 0.95,
         "descricao": "Botão apagar"},
        {"acao": "concluido", "mensagem": "ok"},
    ])
    sessao = agente_ui.SessaoAgenteUI(
        backend=backend, decisor=lambda *_: next(respostas), intervalo_passos=0,
        timeout_total=30, timeout_sem_progresso=30, verificar_cliques=True,
        timeout_confirmacao_destrutiva=3)
    return sessao, backend


def _cartao_falso(monkeypatch, resposta):
    import interface_web
    chamadas = []

    def falso(pergunta, tipo="duvida", *, cancelar=None, resposta_externa=None):
        chamadas.append(pergunta)
        if resposta is None:
            while not (cancelar and cancelar.is_set()):
                time.sleep(0.01)
            return "Pergunta cancelada"
        return resposta

    monkeypatch.setattr(interface_web, "perguntar_usuario_tarefa", falso)
    return chamadas


def test_confirmacao_vira_cartao_com_dono_e_resposta_vai_ao_agente(monkeypatch):
    chamadas = _cartao_falso(monkeypatch, "sim, confirmo")
    sessao, backend = _sessao_destrutiva()
    assert sessao.iniciar("apagar camada", em_thread=True)
    assert sessao.aguardar(3)
    assert chamadas and chamadas[0].startswith("Pergunta do AGENTE VISUAL")
    assert sum(a[0] == "clicar" for a in backend.acoes) == 1


def test_cartao_ambiguo_nunca_libera(monkeypatch):
    _cartao_falso(monkeypatch, "acho que pode, sei lá")
    sessao, backend = _sessao_destrutiva()
    assert sessao.iniciar("apagar camada", em_thread=True)
    assert sessao.aguardar(3)
    assert not any(a[0] == "clicar" for a in backend.acoes)


def test_cartao_fecha_quando_confirmam_por_voz(monkeypatch):
    chamadas = _cartao_falso(monkeypatch, None)
    sessao, backend = _sessao_destrutiva()
    assert sessao.iniciar("apagar camada", em_thread=True)
    _esperar(lambda: sessao.retrato()["estado"] == "aguardando_confirmacao" and chamadas)
    assert sessao.enviar_mensagem("sim, confirmo")
    assert sessao.aguardar(3)
    assert sum(a[0] == "clicar" for a in backend.acoes) == 1


def test_estado_e_parar_pelas_ferramentas(monkeypatch):
    import ferramentas

    _cartao_falso(monkeypatch, None)
    sessao, _ = _sessao_destrutiva()
    agente_ui.definir_sessao_agente_ui(sessao)
    assert sessao.iniciar("apagar camada", em_thread=True)
    _esperar(lambda: sessao.retrato()["estado"] == "aguardando_confirmacao")

    r = ferramentas._estado_agente_visual()
    assert r.ok and not r.mudou
    assert "ESPERANDO O VITOR" in r.texto and "apagar camada" in r.texto

    r = ferramentas._parar_agente_visual()
    assert r.ok
    assert not agente_ui.estado_agente_ui()["ativo"]
    assert "não está rodando" in ferramentas._estado_agente_visual().texto
    assert "já estava parado" in ferramentas._parar_agente_visual().texto


def test_ferramentas_novas_na_mesa():
    import ferramentas
    import mesa_ferramentas

    for nome in ("estado_agente_visual", "parar_agente_visual", "ver_imagem_arquivo"):
        assert nome in ferramentas.CATALOGO
        assert nome in mesa_ferramentas.NUCLEO_GERAL
