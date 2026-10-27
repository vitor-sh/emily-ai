"""Avisos de tarefa saem na voz da Emily, não como relatório."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import modelo  # noqa: E402


def test_aviso_natural_usa_a_personalidade_e_proibe_relatorio(monkeypatch):
    capturado = {}

    def falso(msgs, **_kw):
        capturado["system"], capturado["user"] = msgs[0]["content"], msgs[1]["content"]
        return "Vitor, terminei de aprovar as permissões do Claude, ele já concluiu."

    monkeypatch.setattr(modelo, "_chamar_llm", falso)
    fala = modelo.aviso_natural("Tarefa: vigiar o Claude\nconcluido", tipo="agente visual")
    assert fala.startswith("Vitor, terminei")
    assert modelo.EMILY_PERSONALIDADE[:60] in capturado["system"]
    assert "Evidência:" in capturado["system"] and "Nada de relatório" in capturado["system"]
    assert "Tipo do aviso: agente visual" in capturado["user"]


def test_resposta_com_cara_de_relatorio_e_descartada(monkeypatch):
    monkeypatch.setattr(modelo, "_chamar_llm", lambda *a, **k: "Resumo: tarefa ok\nEvidência: tela")
    assert modelo.aviso_natural("Pronto, liguei a luz.") == "Pronto, liguei a luz."


def test_sem_modelo_o_aviso_ainda_sai(monkeypatch):
    def quebra(*_a, **_k):
        raise RuntimeError("sem rede")

    monkeypatch.setattr(modelo, "_chamar_llm", quebra)
    assert modelo.aviso_natural("  Não consegui   desligar a tomada. ") == "Não consegui desligar a tomada."
    assert modelo.aviso_natural("") == ""


def test_falado_pede_sem_abreviacao(monkeypatch):
    sistemas = []
    monkeypatch.setattr(modelo, "_chamar_llm", lambda msgs, **k: sistemas.append(msgs[0]["content"]) or "ok")
    modelo.aviso_natural("x", falado=True)
    modelo.aviso_natural("x", falado=False)
    assert "voz alta" in sistemas[0] and "voz alta" not in sistemas[1]


def test_confirmacao_destrutiva_do_agente_visual_sai_literal(monkeypatch):
    import agente_ui
    import desktop_backend
    chamado = []
    monkeypatch.setattr(modelo, "aviso_natural", lambda *a, **k: chamado.append(a) or "reescrito")
    falas = []
    sessao = agente_ui.SessaoAgenteUI(backend=desktop_backend.BackendDesktopFalso(),
                                      callback_falar=falas.append, presenca=lambda: True)
    sessao._falar("Responda 'sim, confirmo' ou 'não, cancelar'.", natural=False)
    sessao._falar("Terminei a tarefa.")
    assert falas == ["Responda 'sim, confirmo' ou 'não, cancelar'.", "reescrito"]
    assert len(chamado) == 1
