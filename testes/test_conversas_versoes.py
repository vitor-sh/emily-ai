"""Árvore de mensagens: regenerar guarda a resposta velha como versão."""
import pytest

import conversas


@pytest.fixture
def isolado(monkeypatch, tmp_path):
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    conversas.recarregar()
    yield tmp_path
    conversas.recarregar()


def _textos(cid):
    return [m["texto"] for m in conversas.abrir(cid)]


def _chat_simples():
    cid = conversas.criar("x")
    conversas.acrescentar(cid, "user", "pergunta")
    conversas.acrescentar(cid, "emily", "resposta A")
    conversas.acrescentar(cid, "user", "e depois?")
    conversas.acrescentar(cid, "emily", "continuação A")
    return cid


def test_regenerar_guarda_resposta_velha_como_versao(isolado):
    cid = _chat_simples()
    corte = conversas.truncar_para_regenerar(cid, 1)
    assert corte and _textos(cid) == ["pergunta"]
    conversas.acrescentar(cid, "emily", "resposta B")
    assert _textos(cid) == ["pergunta", "resposta B"]
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 2}}


def test_trocar_versao_volta_a_resposta_e_o_que_veio_depois(isolado):
    cid = _chat_simples()
    conversas.truncar_para_regenerar(cid, 1)
    conversas.acrescentar(cid, "emily", "resposta B")
    ramo = next(c for c in conversas.listar() if c["id"] == cid)["ramo"]

    assert conversas.trocar_versao(cid, 0, 1)
    assert _textos(cid) == ["pergunta", "resposta A", "e depois?", "continuação A"]
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 1}}
    # Ramo sobe: o celular aceita a troca como edição mais nova.
    assert next(c for c in conversas.listar() if c["id"] == cid)["ramo"] > ramo

    assert conversas.trocar_versao(cid, 0, 2)
    assert _textos(cid) == ["pergunta", "resposta B"]
    # Persistiu no banco.
    conversas.recarregar()
    conversas._con = None
    assert _textos(cid) == ["pergunta", "resposta B"]
    assert conversas.versoes(cid)["0"]["total"] == 2


def test_galho_dentro_de_galho(isolado):
    cid = _chat_simples()
    # Regenera a segunda resposta: galho no pedido 2.
    conversas.truncar_para_regenerar(cid, 3)
    conversas.acrescentar(cid, "emily", "continuação B")
    assert conversas.versoes(cid) == {"2": {"total": 2, "atual": 2}}
    # Agora regenera a primeira: o galho do pedido 2 fica dentro da versão 1.
    conversas.truncar_para_regenerar(cid, 1)
    conversas.acrescentar(cid, "emily", "resposta B")
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 2}}
    conversas.trocar_versao(cid, 0, 1)
    assert _textos(cid) == ["pergunta", "resposta A", "e depois?", "continuação B"]
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 1},
                                      "2": {"total": 2, "atual": 2}}
    conversas.trocar_versao(cid, 2, 1)
    assert _textos(cid)[-1] == "continuação A"


def test_regeneracao_que_falha_desfaz_o_galho(isolado):
    cid = _chat_simples()
    originais = conversas.abrir(cid)
    corte = conversas.truncar_para_regenerar(cid, 1)
    assert conversas.restaurar_regeneracao_falha(cid, corte["indice_usuario"],
                                                 corte["ramo"], originais)
    assert _textos(cid) == [m["texto"] for m in originais]
    assert conversas.versoes(cid) == {}


def test_trocar_versao_invalida(isolado):
    cid = _chat_simples()
    assert conversas.trocar_versao(cid, 0, 2) is None
    conversas.truncar_para_regenerar(cid, 1)
    conversas.acrescentar(cid, "emily", "resposta B")
    assert conversas.trocar_versao(cid, 0, 5) is None
    assert conversas.trocar_versao(cid, 1, 1) is None
    assert conversas.trocar_versao(cid, True, 1) is None
    assert conversas.trocar_versao("nao-existe", 0, 1) is None


def test_limite_de_versoes(isolado, monkeypatch):
    monkeypatch.setattr(conversas, "MAX_VERSOES", 3)
    cid = _chat_simples()
    for letra in "BCDE":
        conversas.truncar_para_regenerar(cid, 1)
        conversas.acrescentar(cid, "emily", f"resposta {letra}")
    assert conversas.versoes(cid) == {"0": {"total": 3, "atual": 3}}
    assert _textos(cid)[-1] == "resposta E"


def _meta(cid):
    return next(c for c in conversas.listar() if c["id"] == cid)


def test_sync_do_celular_mesmo_caminho_nao_apaga_versoes(isolado):
    cid = _chat_simples()
    conversas.truncar_para_regenerar(cid, 1)
    conversas.acrescentar(cid, "emily", "resposta B")
    m = _meta(cid)
    # Celular manda o caminho ativo + uma mensagem nova (mesmo ramo, mais novo).
    msgs = [{"papel": x["papel"], "texto": x["texto"], "quando": x["quando"]}
            for x in conversas.abrir(cid)] + [{"papel": "user", "texto": "valeu", "quando": 9}]
    assert conversas.gravar_externa(cid, "x", m["criada"], m["mexida"] + 10, msgs, m["ramo"])
    assert _textos(cid)[-1] == "valeu"
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 2}}
    assert conversas.trocar_versao(cid, 0, 1)
    assert "resposta A" in _textos(cid)


def test_regenerar_no_celular_vira_versao_no_pc(isolado):
    cid = _chat_simples()
    m = _meta(cid)
    msgs = [{"papel": "user", "texto": "pergunta", "quando": 1},
            {"papel": "assistant", "texto": "resposta do celular", "quando": 2}]
    assert conversas.gravar_externa(cid, "x", m["criada"], m["mexida"] + 10, msgs, m["ramo"] + 1)
    assert _textos(cid) == ["pergunta", "resposta do celular"]
    assert conversas.versoes(cid) == {"0": {"total": 2, "atual": 2}}
    conversas.trocar_versao(cid, 0, 1)
    assert _textos(cid) == ["pergunta", "resposta A", "e depois?", "continuação A"]


def test_sync_com_pedido_diferente_descarta_galho_que_nao_bate(isolado):
    cid = _chat_simples()
    conversas.truncar_para_regenerar(cid, 3)
    conversas.acrescentar(cid, "emily", "continuação B")
    m = _meta(cid)
    # Celular reescreveu tudo a partir do primeiro pedido (outro texto).
    msgs = [{"papel": "user", "texto": "outra coisa", "quando": 1}]
    assert conversas.gravar_externa(cid, "x", m["criada"], m["mexida"] + 10, msgs, m["ramo"] + 1)
    assert conversas.versoes(cid) == {}
