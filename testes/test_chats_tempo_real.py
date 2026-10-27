"""Sincronização de chats quase em tempo real (long-poll + aviso à interface)."""

from __future__ import annotations

import threading
import time

import pytest


@pytest.fixture
def acervo(monkeypatch, tmp_path):
    import conversas
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    monkeypatch.setattr(conversas, "_ouvintes_externos", [])
    conversas.recarregar()
    yield conversas
    conversas.recarregar()


def test_espera_volta_na_hora_quando_outro_grava(acervo):
    g0 = acervo.geracao_atual()
    assert g0 >= 0

    def gravar_depois():
        time.sleep(0.4)
        acervo.gravar_externa("cel1", "Do celular", 1.0, time.time(),
                              [{"papel": "user", "texto": "oi", "quando": time.time()}])

    t = threading.Thread(target=gravar_depois)
    inicio = time.monotonic()
    t.start()
    atual, mudou = acervo.esperar_mudanca(g0, timeout=10)
    t.join()
    assert mudou and atual != g0
    assert time.monotonic() - inicio < 3   # não esperou o teto de 10 s


def test_espera_sem_mudanca_respeita_timeout(acervo):
    g0 = acervo.geracao_atual()
    inicio = time.monotonic()
    atual, mudou = acervo.esperar_mudanca(g0, timeout=0.5)
    assert not mudou and atual == g0
    assert 0.4 <= time.monotonic() - inicio < 2


def test_geracao_desconhecida_volta_imediato(acervo):
    _, mudou = acervo.esperar_mudanca(-1, timeout=10)
    assert mudou


def test_criar_renomear_apagar_todos_mudam_a_geracao(acervo):
    vistos = [acervo.geracao_atual()]
    cid = acervo.criar("x")
    acervo.acrescentar(cid, "user", "primeira")
    vistos.append(acervo.geracao_atual())
    acervo.renomear(cid, "Novo nome")
    vistos.append(acervo.geracao_atual())
    acervo.apagar(cid)
    vistos.append(acervo.geracao_atual())
    assert vistos == sorted(set(vistos))   # sempre cresce


def test_gravacao_externa_avisa_interface_uma_vez_por_rajada(acervo):
    recebidos = []
    pronto = threading.Event()

    def ouvinte(cids):
        recebidos.append(set(cids))
        pronto.set()

    acervo.ao_mudar_externo(ouvinte)
    agora = time.time()
    msgs = [{"papel": "user", "texto": "do Android", "quando": agora}]
    assert acervo.gravar_externa("a", "A", 1.0, agora, msgs)
    assert acervo.gravar_externa("b", "B", 1.0, agora, msgs)
    assert pronto.wait(3)
    time.sleep(0.4)
    assert set().union(*recebidos) == {"a", "b"}
    assert len(recebidos) == 1


def test_gravacao_recusada_nao_avisa(acervo):
    recebidos = []
    acervo.ao_mudar_externo(recebidos.append)
    agora = time.time()
    msgs = [{"papel": "user", "texto": "x", "quando": agora}]
    assert acervo.gravar_externa("c", "C", 1.0, agora, msgs)
    time.sleep(0.5)
    recebidos.clear()
    # cópia mais velha: o PC recusa e não deve repintar nada
    assert not acervo.gravar_externa("c", "C velho", 1.0, agora - 100, msgs)
    time.sleep(0.5)
    assert recebidos == []


def test_rotas_do_servidor_delta_e_espera(acervo, monkeypatch):
    import servidor
    monkeypatch.setattr(servidor, "_PONTE_TOKEN", "")
    cliente = servidor.app.test_client()

    delta = cliente.get("/chats/delta?desde=0").get_json()
    g = delta["geracao"]
    assert isinstance(g, int)

    r = cliente.get(f"/chats/espera?geracao={g}&timeout=0.3").get_json()
    assert r == {"ok": True, "geracao": g, "mudou": False}

    resp = cliente.post("/chats/gravar", json={
        "id": "novo", "titulo": "Chat do celular", "criada": 1, "mexida": time.time(),
        "mensagens": [{"papel": "user", "texto": "oi", "quando": time.time()}]})
    assert resp.get_json()["ok"]
    r = cliente.get(f"/chats/espera?geracao={g}&timeout=5").get_json()
    assert r["mudou"] and r["geracao"] > g

    g2 = r["geracao"]
    assert cliente.delete("/chats/apagar/novo").get_json()["ok"]
    r = cliente.get(f"/chats/espera?geracao={g2}&timeout=5").get_json()
    assert r["mudou"]


def test_espera_exige_token(acervo, monkeypatch):
    import servidor
    monkeypatch.setattr(servidor, "_PONTE_TOKEN", "segredo")
    cliente = servidor.app.test_client()
    assert cliente.get("/chats/espera?geracao=0&timeout=0").status_code == 401


def test_interface_repinta_lista_e_chat_aberto(acervo, monkeypatch):
    import sys
    import types
    import interface_web

    pushes = []

    class Janela:
        _cid = "aberto"
        def _push(self, evento, dados):
            pushes.append((evento, dados))

    api = object.__new__(interface_web.Api) if hasattr(interface_web, "Api") else None
    if api is None:
        pytest.skip("classe da API não encontrada")
    api._j = Janela()
    monkeypatch.setattr(interface_web, "_api_registrada", api)
    monkeypatch.setattr(type(api), "_demo_ativo", staticmethod(lambda: False))
    falso_main = types.SimpleNamespace(emily_ocupada=threading.Event())
    monkeypatch.setitem(sys.modules, "main", falso_main)
    historico = []
    import modelo
    monkeypatch.setattr(modelo, "definir_historico", historico.append)

    agora = time.time()
    acervo.gravar_externa("aberto", "Aberto", 1.0, agora,
                          [{"papel": "user", "texto": "veio do celular", "quando": agora}])
    api._ao_mudar_conversas_externas({"aberto"})
    eventos = [e for e, _ in pushes]
    assert eventos == ["conversas", "conversa_sincronizada"]
    assert pushes[1][1]["mensagens"][0]["texto"] == "veio do celular"

    # Com a Emily respondendo, só a lista atualiza (não apaga o streaming).
    pushes.clear()
    falso_main.emily_ocupada.set()
    api._ao_mudar_conversas_externas({"aberto"})
    assert [e for e, _ in pushes] == ["conversas"]

    # Mudança em outra conversa: só a lista.
    pushes.clear()
    falso_main.emily_ocupada.clear()
    api._ao_mudar_conversas_externas({"outra"})
    assert [e for e, _ in pushes] == ["conversas"]
