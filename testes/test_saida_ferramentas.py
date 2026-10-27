import json
import sys

import pytest

import saida_ferramentas as s


def test_truncar_meio_mantem_comeco_e_fim():
    texto = "INICIO\n" + ("x" * 50_000) + "\nERRO FINAL"
    cortado = s.truncar_meio(texto, 1000)
    assert cortado.startswith("Aviso: saída truncada")
    assert "INICIO" in cortado and "ERRO FINAL" in cortado
    assert "tokens cortados" in cortado
    assert s.tokens_aproximados(cortado) < 1100


def test_truncar_meio_nao_toca_texto_que_cabe():
    assert s.truncar_meio("curto", 10) == "curto"


def test_truncar_meio_nao_quebra_acentos():
    texto = "ação " * 5000
    cortado = s.truncar_meio(texto, 200)
    cortado.encode("utf-8")  # não pode levantar
    assert "�" not in cortado


def test_cabeca_cauda_guarda_pontas():
    buf = s.CabecaCauda(100)
    buf.escrever(b"A" * 50)
    for _ in range(100):
        buf.escrever(b"m" * 10)
    buf.escrever(b"FIM")
    texto = buf.texto()
    assert texto.startswith("A" * 50)
    assert texto.endswith("FIM")
    assert buf.omitidos > 0 and "bytes omitidos" in texto


def test_formatar_comando_tem_cabecalho_fixo():
    texto = s.formatar_comando("ok\n", "aviso\n", 2, 1.234)
    assert texto.splitlines()[:3] == ["Código de saída: 2", "Tempo: 1.23 s", "Saída:"]
    assert "ok\n--- erros ---\naviso" in texto
    assert "terminou sem imprimir" in s.formatar_comando("", "", 0, 0)


def test_formatar_comando_mantem_erro_do_fim_de_saida_longa():
    stdout = "\n".join(f"linha {i}" for i in range(20_000)) + "\nerror: build quebrou"
    texto = s.formatar_comando(stdout, "", 1, 3)
    assert "error: build quebrou" in texto and "linha 0" in texto


def test_limitar_resultado_preserva_json_valido():
    dados = {"ok": True, "trabalho": "abc", "saida": "começo " + "y" * 100_000 + " fim"}
    texto = s.limitar_resultado(json.dumps(dados, ensure_ascii=False), 500)
    volta = json.loads(texto)
    assert volta["ok"] is True and volta["trabalho"] == "abc"
    assert volta["saida"].endswith(" fim") and "começo" in volta["saida"]
    assert len(texto.encode()) <= 500 * 4


def test_limitar_resultado_texto_comum():
    texto = s.limitar_resultado("a" * 100_000, 100)
    assert texto.startswith("Aviso: saída truncada")


def test_ambiente_limpo():
    env = s.ambiente_limpo({"PATH": "/bin", "TERM": "xterm-256color"})
    assert env["PATH"] == "/bin" and env["TERM"] == "dumb" and env["PAGER"] == "cat"


def _assistente(*ids):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"id": i, "type": "function",
                            "function": {"name": "x", "arguments": "{}"}} for i in ids]}


def test_normalizar_pares_preenche_resultado_faltando():
    msgs = [{"role": "user", "content": "oi"}, _assistente("a", "b"),
            {"role": "tool", "tool_call_id": "a", "content": "ok"},
            {"role": "user", "content": "e aí?"}]
    saida = s.normalizar_pares(msgs)
    papeis = [(m["role"], m.get("tool_call_id")) for m in saida]
    assert papeis == [("user", None), ("assistant", None), ("tool", "a"), ("tool", "b"), ("user", None)]
    assert saida[3]["content"].startswith("abortado")


def test_normalizar_pares_remove_orfao_e_duplicado():
    msgs = [{"role": "tool", "tool_call_id": "zz", "content": "órfão"},
            _assistente("a"),
            {"role": "tool", "tool_call_id": "a", "content": "1"},
            {"role": "tool", "tool_call_id": "a", "content": "2"}]
    saida = s.normalizar_pares(msgs)
    assert [m.get("content") for m in saida] == ["", "1"]


def test_normalizar_pares_historico_certo_fica_igual():
    msgs = [{"role": "system", "content": "s"}, _assistente("a"),
            {"role": "tool", "tool_call_id": "a", "content": "ok"}]
    assert s.normalizar_pares(msgs) == msgs


@pytest.mark.skipif(sys.platform == "win32", reason="caminho bash/Linux; no Windows vale o PowerShell")
def test_terminal_devolve_formato_novo():
    import terminal
    texto, ok = terminal.executar("printf 'oi'; echo erro >&2; exit 3")
    assert not ok
    assert texto.startswith("Código de saída: 3\nTempo:")
    assert "oi" in texto and "erro" in texto
    texto, ok = terminal.executar("echo $TERM $PAGER")
    assert ok and "dumb cat" in texto


@pytest.mark.skipif(sys.platform == "win32", reason="caminho bash/Linux; no Windows vale o PowerShell")
def test_terminal_remoto_guarda_fim_da_saida(tmp_path):
    import time
    import pc_terminal
    t = pc_terminal.TerminalRemoto(tmp_path)
    r = t.iniciar({"comando": "seq 1 40000; echo ULTIMA", "request_id": "abcdefgh12"}, "t1")
    for _ in range(100):
        if r.get("concluido"):
            break
        time.sleep(0.05)
        r = t.status(r["job_id"])
    assert r["estado"] == "concluido"
    assert r["stdout"].startswith("1\n") and r["stdout"].rstrip().endswith("ULTIMA")
    assert r["saida_truncada"] is True
