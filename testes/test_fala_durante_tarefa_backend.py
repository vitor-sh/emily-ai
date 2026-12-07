"""Complementos ficam no contexto sem trocar o turno pendente."""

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


def test_aviso_de_complemento_pede_proximo_passo_sem_nova_confirmacao():
    import modelo
    assert "próximo passo concreto" in modelo._AVISO_MENSAGEM_DURANTE_TAREFA
    assert "comentario_progresso" not in modelo._AVISO_MENSAGEM_DURANTE_TAREFA
