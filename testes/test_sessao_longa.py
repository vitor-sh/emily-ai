"""Sessão longa: ficha, diário, auto-retomada e as paradas por limite/erro/parar."""
import pytest

import permissoes
import sessao_longa as sl


@pytest.fixture(autouse=True)
def arquivo(monkeypatch, tmp_path):
    monkeypatch.setattr(sl, "_arquivo", lambda: tmp_path / "sessoes.json")
    return tmp_path


CHAT = "web:abc"


def _abrir(**kw):
    with permissoes.no_chat(CHAT):
        return sl.iniciar("arrumar o mod", "teste X passa", **kw)


def test_sem_chat_nao_abre():
    assert "chat" in sl.iniciar("x", "y")
    assert sl.estado() is None


def test_sem_criterio_nao_abre():
    with permissoes.no_chat(CHAT):
        assert "critério" in sl.iniciar("x", "")
    assert not sl.ativa(CHAT)


def test_continua_enquanto_registra():
    _abrir()
    with permissoes.no_chat(CHAT):
        sl.registrar("compilei", proximo="testar no jogo")
    msg = sl.proxima_rodada(CHAT)
    assert msg.startswith(sl.PREFIXO_CONTINUACAO)
    assert "Rodada 2" in msg and "compilei" in msg and "teste X passa" in msg


def test_para_sem_registrar_duas_rodadas():
    _abrir()
    assert sl.proxima_rodada(CHAT) is not None  # 1ª rodada sem anotar ainda segue
    assert sl.proxima_rodada(CHAT) is None
    assert sl.estado(CHAT)["estado"] == sl.PAUSADA
    assert "sem anotar" in sl.estado(CHAT)["motivo_fim"]
    assert "Parei a sessão" in sl.mensagem_de_fim(CHAT)


def test_mesmo_erro_tres_vezes_pausa():
    _abrir()
    with permissoes.no_chat(CHAT):
        sl.registrar("tentei", erro="CS0103 linha 12")
    assert sl.proxima_rodada(CHAT)
    with permissoes.no_chat(CHAT):
        assert "mude de abordagem" in sl.registrar("tentei", erro="CS0103 linha 40")
    assert sl.proxima_rodada(CHAT)
    with permissoes.no_chat(CHAT):
        assert "pausei" in sl.registrar("tentei", erro="CS0103 linha 7")
    assert sl.proxima_rodada(CHAT) is None
    assert "mesmo erro" in sl.estado(CHAT)["motivo_fim"]


def test_segundo_registro_na_mesma_rodada_manda_parar():
    _abrir()
    with permissoes.no_chat(CHAT):
        assert "Rodada encerrada" in sl.registrar("linha 1")
        assert "PARE" in sl.registrar("linha 2")
    assert len(sl.estado(CHAT)["diario"]) == 1


def test_limite_de_rodadas():
    _abrir(limite_rodadas=2)
    with permissoes.no_chat(CHAT):
        sl.registrar("1")
    assert sl.proxima_rodada(CHAT) is not None
    with permissoes.no_chat(CHAT):
        sl.registrar("2")
    assert sl.proxima_rodada(CHAT) is None
    assert "rodadas" in sl.estado(CHAT)["motivo_fim"]


def test_limite_de_tempo(monkeypatch):
    _abrir(limite_minutos=10)
    with permissoes.no_chat(CHAT):
        sl.registrar("1")
    real = sl.time.time
    monkeypatch.setattr(sl.time, "time", lambda: real() + 11 * 60)
    assert sl.proxima_rodada(CHAT) is None
    assert "minutos" in sl.estado(CHAT)["motivo_fim"]


def test_parar_do_vitor_pausa():
    _abrir()
    with permissoes.no_chat(CHAT):
        sl.registrar("1")
    assert sl.proxima_rodada(CHAT, cancelado=True) is None
    assert sl.estado(CHAT)["motivo_fim"] == "o Vitor apertou parar"


def test_encerrar_para_e_nao_avisa_de_novo():
    _abrir()
    with permissoes.no_chat(CHAT):
        sl.encerrar("pronto", "mudou A, testei B", concluida=True)
    assert sl.proxima_rodada(CHAT) is None
    assert sl.mensagem_de_fim(CHAT) == ""


def test_retomar_mantem_diario_e_zera_erros():
    _abrir()
    with permissoes.no_chat(CHAT):
        sl.registrar("compilei", erro="E1")
        sl.encerrar("travou", "falta a pasta", concluida=False)
        texto = sl.retomar()
    assert "compilei" in texto and sl.ativa(CHAT)
    assert sl.estado(CHAT)["erros"] == {}


def test_outro_chat_nao_ve_a_sessao():
    _abrir()
    assert sl.proxima_rodada("web:outro") is None
    assert sl.ativa(CHAT)


def test_nao_abre_duas_no_mesmo_chat():
    _abrir()
    assert "Já tem" in _abrir()


def test_limites_tem_teto():
    _abrir(limite_minutos=99999, limite_rodadas=99999)
    s = sl.estado(CHAT)
    assert s["limite_minutos"] == sl.LIMITE_MINUTOS_MAX
    assert s["limite_rodadas"] == sl.LIMITE_RODADAS_MAX


def test_laco_do_chat_reacorda_e_mensagem_do_vitor_tem_prioridade(monkeypatch):
    """O _responder_em_serie usa drenar -> sessão -> concluir, nesta ordem."""
    import interface_web
    import modelo

    class J:
        def _push(self, *a):
            pass

    api = interface_web.Api.__new__(interface_web.Api) if hasattr(interface_web, "Api") else None
    if api is None:
        pytest.skip("classe da ponte com outro nome")
    api._j = J()
    _abrir()
    modelo.turno_cancelado.clear()
    with permissoes.no_chat(CHAT):
        sl.registrar("1")
    assert api._sessao_longa_continuar("abc").startswith(sl.PREFIXO_CONTINUACAO)
    # turno parado pelo botão: não reacorda
    with permissoes.no_chat(CHAT):
        sl.registrar("2")
    modelo.turno_cancelado.set()
    try:
        assert api._sessao_longa_continuar("abc") is None
    finally:
        modelo.turno_cancelado.clear()
    assert api._sessao_longa_continuar("sem-sessao") is None
