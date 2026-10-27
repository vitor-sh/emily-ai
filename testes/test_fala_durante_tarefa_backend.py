"""Fala do Vitor no meio da tarefa: fica no contexto, some da tela ao reabrir,
não troca o turno pendente e libera o comentário imediato de recebimento."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_conversa_marca_fala_durante_tarefa(tmp_path, monkeypatch):
    import conversas
    monkeypatch.setattr(conversas, "ARQUIVO", tmp_path / "conversas.json")
    monkeypatch.setattr(conversas, "_cache", None)
    monkeypatch.setattr(conversas, "_cache_id", None)
    monkeypatch.setattr(conversas, "_ouvintes_externos", [])
    cid = conversas.criar("faz a tarefa")
    conversas.acrescentar(cid, "user", "faz a tarefa")
    pendente = conversas.turno_pendente(cid)
    assert pendente and pendente["pedido"] == "faz a tarefa"

    conversas.acrescentar(cid, "user", "lembra dos testes", durante_tarefa=True)
    msgs = conversas.abrir(cid)
    assert msgs[-1].get("durante_tarefa") is True
    # A tarefa original continua sendo o turno pendente.
    assert conversas.turno_pendente(cid)["pedido"] == "faz a tarefa"
    # O modelo continua vendo a mensagem.
    assert [m["content"] for m in conversas.para_o_modelo(cid)] == [
        "faz a tarefa", "lembra dos testes"]

    # Mensagem normal não ganha a marca.
    conversas.acrescentar(cid, "emily", "pronto")
    conversas.acrescentar(cid, "user", "valeu")
    assert "durante_tarefa" not in conversas.abrir(cid)[-1]


def test_filtro_libera_comentario_depois_da_fala_do_vitor():
    import modelo
    agora = [0.0]
    filtro = modelo.FiltroComentarios(relogio=lambda: agora[0])
    assert filtro.deixa("Começando pelo código.")
    filtro.passo()
    # Logo em seguida, um comentário normal é segurado...
    assert not filtro.deixa("Lendo mais um arquivo.")
    # ...mas depois que o Vitor fala no meio da tarefa, o próximo passa.
    filtro.liberar_proximo()
    assert filtro.deixa("Vi tua mensagem, Vitor, vou incluir isso.")
    # E só esse: o seguinte volta à regra normal.
    assert not filtro.deixa("Outro comentário.")


def test_aviso_pede_comentario_de_recebimento():
    import modelo
    assert "comentario_progresso" in modelo._AVISO_MENSAGEM_DURANTE_TAREFA
