"""Geração longa e saudável não estoura o prazo de reconexão; falha aparece no chat.

Regressão de 11/12: com contexto grande o modelo levava 2 a 5 min por volta.
O prazo de 300 s de reconexão contava desde o início da chamada, mesmo com o
stream entregando dados, e cortava a geração com "stream ficou 1s sem entregar
dados". A tarefa parava com o botão Continuar e sem erro visível no chat.
"""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

import llm
from recuperacao_rede import RecuperacaoRede


class Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def _pedaco(texto):
    return SimpleNamespace(choices=[SimpleNamespace(
        delta=SimpleNamespace(content=texto, tool_calls=None), finish_reason=None)])


def test_renovar_recomeca_o_prazo_sem_devolver_tentativas():
    relogio = Relogio()
    rec = RecuperacaoRede(10, clock=relogio, max_tentativas=3)
    assert rec.reservar_tentativa()
    relogio.t = 9
    assert rec.restante() == pytest.approx(1)
    rec.renovar()
    assert rec.restante() == pytest.approx(10)
    assert rec.tentativas == 1


def test_stream_com_ferramentas_mais_longo_que_o_prazo_termina(monkeypatch):
    relogio = Relogio()
    rec = RecuperacaoRede(10, clock=relogio)

    def lento():
        # 6 pedaços, 4 s entre cada um: 24 s no total, mais que o prazo de 10 s.
        for i in range(6):
            relogio.t += 4
            yield _pedaco(f"parte{i} ")

    fluxo = llm.FluxoComFerramentas(lento())
    fluxo.configurar_reconexao(lambda: (_ for _ in ()).throw(AssertionError("não deveria reabrir")),
                               recuperacao=rec, timeout_leitura=60)
    assert fluxo.quer_ferramenta() is False
    assert fluxo.texto_integral() == "".join(f"parte{i} " for i in range(6))


def test_stream_de_texto_mais_longo_que_o_prazo_termina(monkeypatch):
    relogio = Relogio()
    rec = RecuperacaoRede(10, clock=relogio)

    def lento():
        for i in range(5):
            relogio.t += 4
            yield f"t{i}"

    fluxo = llm.FluxoTextoRecuperavel(lento(), lambda: iter([]), rec, timeout_leitura=60)
    assert "".join(fluxo) == "t0t1t2t3t4"


def test_stream_parado_de_verdade_ainda_desiste(monkeypatch):
    """Sem dados chegando, o prazo continua valendo e a reconexão tem limite."""
    rec = RecuperacaoRede(0.3)
    trava = threading.Event()

    def mudo():
        yield _pedaco("")
        trava.wait(5)
        yield _pedaco("tarde demais")

    monkeypatch.setattr(llm, "fechar_pools_http", lambda: None)
    monkeypatch.setattr(llm, "_espera_backoff", lambda _i: 0)
    fluxo = llm.FluxoComFerramentas(mudo())
    fluxo.configurar_reconexao(lambda: (_ for _ in ()).throw(llm.ErroTransporte("fora")),
                               recuperacao=rec, timeout_leitura=0.2)
    try:
        with pytest.raises(llm.ErroTransporte):
            fluxo.quer_ferramenta()
            fluxo.texto_integral()
    finally:
        trava.set()


def test_falha_avisa_o_erro_antes_de_pausar(monkeypatch):
    import ferramentas
    import modelo

    monkeypatch.setattr(llm, "chamar_com_ferramentas",
                        lambda *_a, **_k: (_ for _ in ()).throw(
                            llm.ErroTransporte("stream interrompido: stream ficou 1s sem entregar dados")))
    monkeypatch.setattr(ferramentas, "esquemas_com_dominios", lambda *_a, **_k: [])
    monkeypatch.setattr(modelo, "_mensagens_para_turno", lambda _extra="", **_kw: [])
    monkeypatch.setattr(modelo, "_promessa_pendente_consumir", lambda: "")
    monkeypatch.setattr(modelo, "_checkpoint_da_falha", lambda *_a, **_k: True)
    eventos = []
    anterior = list(modelo.historico)
    try:
        modelo.historico.clear()
        modelo.conversar_com_ferramentas(
            "Continua a tarefa", on_progresso=lambda fase, dados: eventos.append((fase, dados)))
    finally:
        modelo.historico[:] = anterior
    fases = [f for f, _ in eventos]
    assert "erro_conexao" in fases and "tarefa_pausada" in fases
    assert fases.index("erro_conexao") < fases.index("tarefa_pausada")
    motivo = dict(eventos)["tarefa_pausada"].get("motivo", "")
    assert "não voltou" in motivo


def test_interface_mostra_o_erro_e_o_motivo_da_pausa(monkeypatch):
    import conversas
    import interface_web

    monkeypatch.setattr(conversas, "atualizar_turno_pendente", lambda *_a, **_k: None)
    janela = interface_web.JanelaEmily.__new__(interface_web.JanelaEmily)
    janela._cid = "chat-x"
    janela._turno_cid = "chat-x"
    janela._turno_lock = threading.Lock()
    janela._filtro_tags_stream = interface_web._FiltroStreamingTagsDeVoz()
    enviados = []
    janela._push = lambda evento, dados: enviados.append((evento, dados))
    janela.progresso_evento("erro_conexao", {"mensagem": "A conexão caiu"})
    janela.progresso_evento("tarefa_pausada", {"motivo": "A conexão caiu"})
    fases = [d["fase"] for e, d in enviados if e == "progresso"]
    assert fases == ["erro_conexao", "tarefa_pausada"]
    assert janela._turno_parado is True


def _cfg(base_url, timeout=300.0):
    return llm.ProvedorConfig(
        id="omniroute", nome_exibicao="Kiro", base_url=base_url, env_chave="X",
        env_chave_opcional=False, modelo_padrao="kr/claude-opus-5.5",
        modelos_csv=["kr/claude-opus-5.5"], timeout=timeout, rpm=60, tipo="openai")


def test_gateway_kiro_espera_a_ferramenta_inteira(monkeypatch):
    """Regressão de 11/12: o gateway só repassa a ferramenta quando ela termina.

    Patches grandes deixavam o stream mudo por 70 a 170 s; com 60 s a Emily
    cortava e pedia de novo 17 vezes até parar a tarefa por "falha de conexão".
    """
    monkeypatch.delenv("EMILY_STREAM_IDLE_TIMEOUT", raising=False)
    monkeypatch.delenv("EMILY_STREAM_IDLE_TIMEOUT_KIRO", raising=False)
    assert llm._ociosidade_stream(_cfg("http://127.0.0.1:20135/v1")) == 300
    assert llm._ociosidade_stream(_cfg("http://127.0.0.1:20135/v1/", timeout=600)) == 600
    assert llm._ociosidade_stream(_cfg("http://localhost:20128/v1")) == 60
    assert llm._ociosidade_stream(None) == 60
    monkeypatch.setenv("EMILY_STREAM_IDLE_TIMEOUT_KIRO", "420")
    assert llm._ociosidade_stream(_cfg("http://127.0.0.1:20135/v1")) == 420


def test_aviso_de_reconexao_mostra_o_teto_real():
    """O chat mostrava "tentativa 13/3": o 3 era o padrão, o teto real vem do episódio."""
    avisos = []
    rec = RecuperacaoRede(60, max_tentativas=18)

    def cai():
        raise ConnectionError("caiu")
        yield  # noqa: unreachable - gerador

    def volta():
        return iter([_pedaco("ok")])

    fluxo = llm.FluxoComFerramentas(cai())
    fluxo.configurar_reconexao(volta, avisar=lambda t, lim: avisos.append((t, lim)),
                               recuperacao=rec, timeout_leitura=5)
    monkeypatch_espera = rec.espera
    rec.espera = lambda _s: True
    try:
        assert fluxo.quer_ferramenta() is False
    finally:
        rec.espera = monkeypatch_espera
    assert avisos[0] == (1, 18)
    assert avisos[-1] == (0, 18)


def test_timeout_http_do_gateway_kiro_acompanha_a_ociosidade(monkeypatch):
    """Regressão de 11/12: o httpx cortava o stream mudo em 60 s com ReadTimeout.

    Subir só a ociosidade da Emily não bastava; 14 quedas custaram 37 min numa
    tarefa de 57 min, e cada uma jogava fora o raciocínio já feito.
    """
    monkeypatch.delenv("EMILY_STREAM_IDLE_TIMEOUT", raising=False)
    monkeypatch.delenv("EMILY_STREAM_IDLE_TIMEOUT_KIRO", raising=False)
    pedidos = []

    class Cliente:
        def with_options(self, **kw):
            pedidos.append(kw)
            return self

    rec = RecuperacaoRede(900)
    marca = llm._recuperacao_http.set(rec)
    try:
        llm._cliente_para_tentativa(Cliente(), True, "http://127.0.0.1:20135/v1", 300)
        llm._cliente_para_tentativa(Cliente(), True, "http://localhost:20128/v1", 300)
        llm._cliente_para_tentativa(Cliente(), False, "http://127.0.0.1:20135/v1", 300)
    finally:
        llm._recuperacao_http.reset(marca)
    assert [p["timeout"] for p in pedidos] == [300, 60, 90]
