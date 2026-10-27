"""Queda de conexão/erro interno grava o ponto exato da tarefa para retomar."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def test_falha_grava_checkpoint_com_ferramenta_rodando(tmp_path, monkeypatch):
    import modelo
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    monkeypatch.setattr(tp.contexto_chat, "archive", lambda msgs: "arq")
    monkeypatch.setattr(modelo, "_meta_retomada", lambda motor, interrompido=False: {"sessoes_programacao": ["s9"]})
    hist = [{"role": "user", "content": "corrige"}]
    turno = hist + [{"role": "assistant", "content": "", "tool_calls": [
        {"id": "c1", "type": "function",
         "function": {"name": "programacao_executar", "arguments": json.dumps({"comando": "pytest"})}}]}]
    motor = SimpleNamespace(usou_ferramenta=True, execucoes=[])
    modelo._checkpoint_da_falha("k", hist, turno, motor)
    texto = tp.restore("k", hist)["content"]
    assert "programacao_executar" in texto and "SEM RESULTADO" in texto and "s9" in texto


def test_falha_sem_ferramenta_nao_grava(tmp_path, monkeypatch):
    import modelo
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    hist = [{"role": "user", "content": "oi"}]
    modelo._checkpoint_da_falha("k", hist, hist, SimpleNamespace(usou_ferramenta=False, execucoes=[]))
    assert tp.restore("k", hist) is None


def test_os_dois_except_do_laco_gravam_checkpoint():
    fonte = (Path(__file__).resolve().parent.parent / "modelo.py").read_text(encoding="utf-8")
    for marca in ("Falha no laço de ferramentas", "Erro inesperado no laço de ferramentas"):
        i = fonte.index(marca)
        assert "_checkpoint_da_falha(chave_tarefa, ancora_tarefa, turno, motor)" in fonte[i:i + 400]
