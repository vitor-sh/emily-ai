"""Retomada fiel: registro de ações (com a que caiu no meio) e sem cutucada falsa do Vitor."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _call(cid, nome, args):
    return {"id": cid, "type": "function", "function": {"name": nome, "arguments": json.dumps(args)}}


def _turno():
    hist = [{"role": "user", "content": "corrige a retomada"}]
    msgs = hist + [
        {"role": "assistant", "content": "", "tool_calls": [_call("c1", "programacao_ler", {"arquivo": "modelo.py"})]},
        {"role": "tool", "tool_call_id": "c1", "content": "linhas 1-50 de modelo.py"},
        {"role": "assistant", "content": "", "tool_calls": [_call("c2", "programacao_executar", {"comando": "pytest"})]},
    ]
    return hist, msgs


def test_acoes_marcam_chamada_sem_resultado():
    import tarefa_pendente as tp
    _, msgs = _turno()
    lista = tp.acoes(msgs)
    assert [a["ferramenta"] for a in lista] == ["programacao_ler", "programacao_executar"]
    assert lista[0]["resultado"].startswith("linhas 1-50")
    assert lista[1].get("sem_resultado") is True


def test_restore_lista_acoes_em_ordem_e_avisa_a_que_caiu(tmp_path, monkeypatch):
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    monkeypatch.setattr(tp.contexto_chat, "archive", lambda msgs: "arq")
    hist, msgs = _turno()
    tp.save("k", hist, msgs, {"sessoes_programacao": ["s1"]})
    msg = tp.restore("k", hist + [{"role": "user", "content": "continua"}])
    texto = msg["content"]
    assert "Ações já executadas" in texto
    assert texto.index("programacao_ler") < texto.index("programacao_executar")
    assert "SEM RESULTADO" in texto
    assert "s1" in texto


def test_registro_antigo_sem_acoes_continua_restaurando(tmp_path, monkeypatch):
    import tarefa_pendente as tp
    monkeypatch.setattr(tp, "ROOT", tmp_path / "pend")
    tp.ROOT.mkdir(parents=True)
    hist = [{"role": "user", "content": "x"}]
    tp._path("v").write_text(json.dumps({"anchor": tp._hash(hist), "count": 1, "archive": "a", "evidence": []}))
    msg = tp.restore("v", hist)
    assert msg and "Ações já executadas" not in msg["content"]


def test_checagem_de_rumo_nao_finge_ser_o_vitor():
    fonte = (Path(__file__).resolve().parent.parent / "modelo.py").read_text(encoding="utf-8")
    assert "volta == 14" not in fonte
    inicio = fonte.index("Checagem automática de rumo")
    trecho = fonte[inicio:inicio + 1500]
    assert 'turno.append({"role": "system", "content": recado})' in trecho
    assert '"role": "user", "content": recado' not in trecho


def test_checkpoint_gravado_antes_de_executar():
    fonte = (Path(__file__).resolve().parent.parent / "modelo.py").read_text(encoding="utf-8")
    antes = fonte.index("Checkpoint ANTES de executar")
    executa = fonte.index("execucoes = motor.executar(chamadas", antes)
    assert "tarefa_pendente.save(" in fonte[antes:executa]
