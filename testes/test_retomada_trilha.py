"""Retomada pela trilha real e falas literais na compactação (referência: Codex)."""
import copy
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import contexto_chat as c
import tarefa_pendente as tp


def _call(cid, nome, args):
    return {"id": cid, "type": "function", "function": {"name": nome, "arguments": json.dumps(args)}}


def test_trilha_reconstroi_pares_do_trecho_parado(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "ROOT", tmp_path)
    turno = [
        {"role": "system", "content": "persona"},
        {"role": "user", "content": "pedido antigo"},
        {"role": "assistant", "content": "", "tool_calls": [_call("x0", "ler", {})]},
        {"role": "tool", "tool_call_id": "x0", "content": "de outro pedido"},
        {"role": "user", "content": "continua"},
        {"role": "system", "content": tp.MARKER + "{}"},
        {"role": "assistant", "content": "lendo", "tool_calls": [_call("a", "ler", {"f": 1})]},
        {"role": "tool", "tool_call_id": "a", "content": "Z" * 40000 + "FIM"},
        {"role": "assistant", "content": "", "tool_calls": [_call("b", "executar_terminal", {})]},
    ]
    trilha = tp.trilha(c.archive(turno))
    assert [m["role"] for m in trilha] == ["assistant", "tool", "assistant", "tool"]
    assert trilha[0]["tool_calls"][0]["id"] == "a"
    assert trilha[1]["content"].endswith("FIM") and len(trilha[1]["content"]) < 40000
    assert trilha[3]["tool_call_id"] == "b"  # a que caiu ganha resultado sintético


def test_trilha_respeita_orcamento_e_arquivo_invalido(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "ROOT", tmp_path)
    turno = [{"role": "user", "content": "faça"}]
    for i in range(30):
        turno += [{"role": "assistant", "content": "", "tool_calls": [_call(f"c{i}", "ler", {})]},
                  {"role": "tool", "tool_call_id": f"c{i}", "content": f"r{i} " + "y" * 3000}]
    trilha = tp.trilha(c.archive(turno), limite_tokens=5000)
    assert trilha and trilha[0]["role"] == "assistant"
    assert trilha[-1]["content"].startswith("r29")
    assert len(trilha) < 60
    assert tp.trilha("../x") == [] and tp.trilha("0" * 64) == []


def test_compactacao_mantem_falas_recentes_literais(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.setattr(c, "profile", lambda m: {"model": m, "limit": 60000, "effective_limit": 57000,
                                                 "threshold": 35000, "source": "t"})
    msgs = [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"item-{i}\n" + "fala abcdefg " * 110} for i in range(90)]
    def resumo(m, _):
        r = {k: [] for k in c.KEYS}
        r["detalhes_exatos"] = ["x"]
        return r
    out, estado = c.prepare(copy.deepcopy(msgs), [], "cx/gpt-6-sol", summarize=resumo)
    assert estado["compacted"]
    memoria = next(i for i, m in enumerate(out) if str(m.get("content")).startswith(c.MARKER))
    resto = out[memoria + 1:]
    n = next(n for n in range(len(resto)) if resto[n:] == msgs[len(msgs) - (len(resto) - n):])
    fixadas, mantidas = resto[:n], resto[n:]
    corte = len(msgs) - len(mantidas)
    assert len(mantidas) >= 24
    assert fixadas and all(m["role"] == "user" for m in fixadas)
    falas_cortadas = [m for m in msgs[:corte] if m["role"] == "user"]
    assert fixadas == falas_cortadas[-len(fixadas):]  # as mais recentes, literais e em ordem
    # Reabrir a mesma conversa reaproveita resumo e falas sem chamar o modelo.
    chamadas = []
    segundo, _ = c.prepare(copy.deepcopy(msgs), [], "cx/gpt-6-sol",
                           summarize=lambda m, n: chamadas.append(1) or resumo(m, n))
    assert not chamadas and segundo == out
