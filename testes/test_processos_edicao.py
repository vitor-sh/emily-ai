import sys
import time

import pytest

import edicao_arquivos as ed
import politica_agente as pa
import processos


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="processos via bash")


def _bash(cmd):
    return ["/bin/bash", "-c", cmd]


# ── Processos (unified exec do Codex) ──

def test_comando_curto_volta_com_codigo():
    texto, ok, terminou, codigo = processos.rodar(_bash("echo oi; exit 3"), "x", esperar_ms=5000)
    assert terminou and codigo == 3 and not ok
    assert texto.startswith("Código de saída: 3") and "oi" in texto


def test_comando_longo_vira_sessao_e_e_acompanhado():
    texto, ok, terminou, _ = processos.rodar(
        _bash("echo comecou; sleep 1.2; echo meio; sleep 1.2; echo fim"), "longo", esperar_ms=300)
    assert ok and not terminou and "sessao_id" in texto and "comecou" in texto
    sid = int(texto.split("sessao_id: ")[1].split()[0])
    assert str(sid) in processos.listar()
    vistos = ""
    for _ in range(10):
        texto, ok = processos.ler(sid, esperar_ms=5000)
        vistos += texto
        if "Código de saída" in texto:
            break
    assert "Código de saída: 0" in texto and "fim" in vistos
    assert "comecou" not in texto  # só o que é novo volta
    assert "Não existe processo" in processos.ler(sid)[0]


def test_comando_sem_terminal_nao_trava_esperando_entrada():
    # `cat` sem arquivo lê a entrada: com a entrada fechada, termina na hora.
    texto, ok, terminou, codigo = processos.rodar(_bash("cat; echo fim"), "cat", esperar_ms=3000)
    assert terminou and "fim" in texto


def test_enviar_stdin_e_parar():
    texto, ok, terminou, _ = processos.rodar(
        _bash("read -p 'continuar? ' r; echo resposta=$r; sleep 30"), "pergunta", esperar_ms=400,
        interativo=True)
    sid = int(texto.split("sessao_id: ")[1].split()[0])
    texto, ok = processos.ler(sid, enviar="s", esperar_ms=800)
    assert ok and "resposta=s" in texto
    texto, ok = processos.ler(sid, parar=True)
    assert ok and "encerrado" in texto
    assert "Não existe processo" in processos.ler(sid)[0]


def test_saida_enorme_vem_com_comeco_e_fim():
    texto, ok, terminou, _ = processos.rodar(_bash("seq 1 300000; echo ULTIMA"), "seq", esperar_ms=20000)
    assert terminou and ok and "ULTIMA" in texto and "\n1\n" in "\n" + texto
    assert len(texto) < 60_000


def test_cancelar_evento_mata_o_processo():
    import threading
    ev = threading.Event()
    threading.Timer(0.3, ev.set).start()
    inicio = time.monotonic()
    texto, ok, terminou, _ = processos.rodar(_bash("sleep 20"), "sleep", esperar_ms=10000, cancelar=ev)
    assert terminou and time.monotonic() - inicio < 5


def test_terminal_devolve_sessao_quando_nao_termina(monkeypatch):
    import permissoes, terminal
    monkeypatch.setattr(permissoes, "sandbox_disponivel", lambda: False)
    monkeypatch.setattr(permissoes, "modo", lambda: "padrao")
    texto, ok = terminal.executar("sleep 2; echo pronto", esperar_ms=300)
    assert ok and "sessao_id" in texto
    sid = int(texto.split("sessao_id: ")[1].split()[0])
    for _ in range(5):
        texto, ok = processos.ler(sid, esperar_ms=5000)
        if "Código de saída" in texto:
            break
    assert "pronto" in texto and "Código de saída: 0" in texto


def test_cancelar_terminal_para_os_em_segundo_plano(monkeypatch):
    import permissoes, terminal
    monkeypatch.setattr(permissoes, "sandbox_disponivel", lambda: False)
    texto, _ = terminal.executar("sleep 30", esperar_ms=250)
    assert "sessao_id" in texto
    assert "interrompido" in terminal.cancelar()


# ── Edição tolerante (apply_patch / seek_sequence do Codex) ──

def test_edita_trecho_exato(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("def main():\n    print('oi')\n    return 1\n")
    texto = ed.editar(str(f), "    print('oi')", "    print('olá')")
    assert f.read_text() == "def main():\n    print('olá')\n    return 1\n"
    assert "+    print('olá')" in texto and "Não precisa reler" in texto


def test_tolera_espaco_e_pontuacao_tipografica(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text('    titulo = "Emily — PC"   \n    outro = 1\n')
    ed.editar(str(f), 'titulo = “Emily - PC”', 'titulo = "Emily"')
    assert f.read_text() == '    titulo = "Emily"\n    outro = 1\n'


def test_ambiguo_pede_mais_contexto(tmp_path):
    f = tmp_path / "c.txt"
    f.write_text("x = 1\ny = 2\nx = 1\n")
    with pytest.raises(ed.ErroEdicao, match="2 vezes"):
        ed.editar(str(f), "x = 1", "x = 9")
    ed.editar(str(f), "x = 1", "x = 9", todas=True)
    assert f.read_text() == "x = 9\ny = 2\nx = 9\n"


def test_nao_achado_aponta_o_mais_parecido(tmp_path):
    f = tmp_path / "d.txt"
    f.write_text("porta = 8080\nhost = localhost\n")
    with pytest.raises(ed.ErroEdicao, match="linha 1"):
        ed.editar(str(f), "porta = 9090", "porta = 1")
    assert f.read_text() == "porta = 8080\nhost = localhost\n"


def test_ler_numera_e_pagina(tmp_path):
    f = tmp_path / "e.txt"
    f.write_text("\n".join(f"l{i}" for i in range(1, 11)) + "\n")
    texto = ed.ler(str(f), inicio=3, linhas=2)
    assert "\n3  l3\n4  l4" in texto and "inicio=5" in texto


def test_editar_pode_ser_desfeito(tmp_path):
    import desfazer
    f = tmp_path / "g.txt"
    f.write_text("antes\n")
    ed.editar(str(f), "antes", "depois")
    assert f.read_text() == "depois\n"
    assert "Desfiz" in desfazer.desfazer_ultima_acao()
    assert f.read_text() == "antes\n"


def test_editar_fora_das_pastas_liberadas_pergunta(monkeypatch, tmp_path):
    import ferramentas, permissoes
    monkeypatch.setattr(permissoes, "modo", lambda: "padrao")
    monkeypatch.setattr(permissoes, "pastas_liberadas", lambda: [tmp_path / "liberada"])
    f = tmp_path / "fora.txt"
    f.write_text("a\n")
    d = permissoes.decidir_ferramenta(ferramentas.CATALOGO["editar_arquivo"],
                                      {"caminho": str(f), "buscar": "a", "substituir": "b"})
    assert d.acao == permissoes.PERGUNTAR


# ── Revisão só quando vale a pena ──

class _E:
    def __init__(self, ok=True):
        self.repetida = self.escalonou = False
        self.resultado = type("R", (), {"ok": ok})()


def test_revisao_seletiva():
    assert not pa.precisa_revisar("Pronto, liguei a luz do quarto.", [_E()])
    assert pa.precisa_revisar("Liguei.", [_E(ok=False)])
    assert pa.precisa_revisar("Ainda falta aplicar a mudança.", [_E()])
    assert pa.precisa_revisar("Vou abrir o site agora.", [])
    assert pa.precisa_revisar("Feito.", [_E()], pendente=True)
    assert pa.precisa_revisar("", [_E()])


def test_revisar_se_preciso_nao_chama_llm_em_resposta_comum(monkeypatch):
    import llm
    monkeypatch.setattr(llm, "chamar", lambda *a, **k: pytest.fail("chamou a revisão"))
    r = pa.revisar_se_preciso("liga a luz", "Pronto, liguei.", [{"role": "tool", "content": "ok"}],
                              "conversa", execucoes=[_E()])
    assert r == {"continuar": False, "texto": "Pronto, liguei."}


# ── Terminal interativo (PTY) ──

def test_interativo_tem_terminal_de_verdade():
    texto, ok, terminou, codigo = processos.rodar(
        _bash("[ -t 0 ] && [ -t 1 ] && echo TEM_TTY || echo SEM_TTY"), "tty",
        esperar_ms=5000, interativo=True)
    assert terminou and "TEM_TTY" in texto
    texto, *_ = processos.rodar(_bash("[ -t 1 ] && echo TEM_TTY || echo SEM_TTY"), "pipe", esperar_ms=5000)
    assert "SEM_TTY" in texto


def test_interativo_responde_menu_e_limpa_codigos():
    script = ("printf '\\033[1;32mEscolha:\\033[0m '; read -r r; "
              "printf 'baixando 10%%\\rbaixando 100%%\\n'; echo escolheu=$r")
    texto, ok, terminou, _ = processos.rodar(_bash(script), "menu", esperar_ms=600, interativo=True)
    assert not terminou and "Escolha:" in texto and "\x1b" not in texto
    sid = int(texto.split("sessao_id: ")[1].split()[0])
    texto, ok = processos.ler(sid, enviar="2", esperar_ms=2000)
    for _ in range(5):
        if "Código de saída" in texto:
            break
        texto, ok = processos.ler(sid, esperar_ms=5000)
    assert "escolheu=2" in texto and "baixando 100%" in texto
    assert "baixando 10%" not in texto.replace("baixando 100%", "")


def test_interativo_ctrl_c_interrompe():
    texto, *_ = processos.rodar(_bash("echo pronto; sleep 30"), "sleep", esperar_ms=500, interativo=True)
    sid = int(texto.split("sessao_id: ")[1].split()[0])
    texto, ok = processos.ler(sid, enviar="ctrl-c", esperar_ms=3000)
    for _ in range(3):
        if "Código de saída" in texto:
            break
        texto, ok = processos.ler(sid, esperar_ms=5000)
    assert "Código de saída" in texto


def test_limpar_terminal():
    assert processos.limpar_terminal("\x1b[31mvermelho\x1b[0m") == "vermelho"
    assert processos.limpar_terminal("10%\r50%\r100%\nfim") == "100%\nfim"
    assert processos.limpar_terminal("\x1b]0;titulo\x07ok") == "ok"
