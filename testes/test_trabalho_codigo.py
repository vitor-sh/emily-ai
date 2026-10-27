"""Programação confiável: patch atômico, pontos de restauração, plano e portão de verificação."""
import json
import subprocess
import sys

import pytest

import patch_arquivos as pa
import pontos_restauracao as pr
import trabalho_codigo as tc


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "PASTA", tmp_path / "pontos")
    r = tmp_path / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=r, check=True)
    (r / "app.py").write_text("def soma(a, b):\n    return a + b\n")
    (r / ".gitignore").write_text("*.log\n")
    (r / "ignorado.log").write_text("segredo\n")
    subprocess.run(["git", "add", "app.py", ".gitignore"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base"], cwd=r, check=True)
    return r


# ── Patch (formato do Codex) ──

def test_patch_varios_arquivos_add_update_move_delete(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\ny = 2\n")
    (tmp_path / "b.py").write_text("print('b')\n")
    (tmp_path / "c.txt").write_text("velho\n")
    texto = pa.aplicar("""*** Begin Patch
*** Update File: a.py
 x = 1
-y = 2
+y = 3
*** Update File: b.py
*** Move to: pacote/b2.py
-print('b')
+print('b2')
*** Add File: pacote/__init__.py
+# novo
*** Delete File: c.txt
*** End Patch""", str(tmp_path))
    assert (tmp_path / "a.py").read_text() == "x = 1\ny = 3\n"
    assert not (tmp_path / "b.py").exists() and (tmp_path / "pacote/b2.py").read_text() == "print('b2')\n"
    assert (tmp_path / "pacote/__init__.py").read_text() == "# novo\n"
    # O move conta o caminho antigo (apagado) e o novo: 5 arquivos tocados.
    assert not (tmp_path / "c.txt").exists() and "5 arquivo(s)" in texto


def test_patch_e_tudo_ou_nada(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "b.py").write_text("y = 1\n")
    with pytest.raises(pa.ErroPatch, match="b.py, trecho 1"):
        pa.aplicar("""*** Begin Patch
*** Update File: a.py
-x = 1
+x = 2
*** Update File: b.py
-linha que não existe
+z
*** End Patch""", str(tmp_path))
    assert (tmp_path / "a.py").read_text() == "x = 1\n"     # a primeira mudança NÃO foi gravada


def test_patch_usa_contexto_arroba_para_desambiguar(tmp_path):
    (tmp_path / "m.py").write_text("def a():\n    return 0\n\ndef b():\n    return 0\n")
    pa.aplicar("""*** Begin Patch
*** Update File: m.py
@@ def b():
-    return 0
+    return 1
*** End Patch""", str(tmp_path))
    assert (tmp_path / "m.py").read_text() == "def a():\n    return 0\n\ndef b():\n    return 1\n"


def test_patch_tolera_texto_em_volta_e_indentacao(tmp_path):
    (tmp_path / "m.py").write_text("class X:\n    def f(self):\n        return 1\n")
    pa.aplicar("""Aqui está o patch:
```
*** Begin Patch
*** Update File: m.py
-def f(self):
-    return 1
+def f(self):
+    return 2
*** End Patch
```""", str(tmp_path))
    assert (tmp_path / "m.py").read_text() == "class X:\n    def f(self):\n        return 2\n"


@pytest.mark.parametrize("ruim,erro", [
    ("sem marcadores", "Begin Patch"),
    ("*** Begin Patch\n*** Add File: x.py\nsem mais\n*** End Patch", r"começa com '\+'"),
    ("*** Begin Patch\n*** Update File: nao_existe.py\n-a\n+b\n*** End Patch", "não existe"),
])
def test_patch_mal_formado_explica_o_erro(tmp_path, ruim, erro):
    with pytest.raises(pa.ErroPatch, match=erro):
        pa.aplicar(ruim, str(tmp_path))


# ── Pontos de restauração ──

def test_ponto_git_nao_toca_stage_nem_ignorados_e_restaura(repo):
    status = lambda: subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    antes = status()
    ident = pr.garantir(repo / "app.py", "t1")
    assert pr.garantir(repo / "novo.py", "t1") == ident          # um ponto por turno
    (repo / "app.py").write_text("quebrado\n")
    (repo / "novo.py").write_text("x\n")
    assert "app.py" in pr.diff(ident, str(repo))
    pr.restaurar(ident, str(repo))
    assert (repo / "app.py").read_text() == "def soma(a, b):\n    return a + b\n"
    assert not (repo / "novo.py").exists() and (repo / "ignorado.log").exists()
    assert status() == antes
    branches = subprocess.run(["git", "branch", "--list"], cwd=repo, capture_output=True, text=True).stdout
    assert "emily" not in branches


def test_restaurar_tambem_pode_ser_desfeito(repo):
    ident = pr.garantir(repo / "app.py", "t2")
    (repo / "app.py").write_text("versao nova\n")
    r = pr.restaurar(ident, str(repo))
    pr.restaurar(r["ponto_do_estado_anterior"], str(repo))
    assert (repo / "app.py").read_text() == "versao nova\n"


def test_ponto_fora_de_git_guarda_cada_arquivo(tmp_path, monkeypatch):
    monkeypatch.setattr(pr, "PASTA", tmp_path / "pontos")
    pasta = tmp_path / "solto"
    pasta.mkdir()
    (pasta / "a.txt").write_text("orig\n")
    ident = pr.garantir(pasta / "a.txt", "t3")
    pr.garantir(pasta / "b.txt", "t3")
    (pasta / "a.txt").write_text("mudou\n")
    (pasta / "b.txt").write_text("criado\n")
    pr.restaurar(ident)
    assert (pasta / "a.txt").read_text() == "orig\n" and not (pasta / "b.txt").exists()


# ── Plano e portão de verificação ──

@pytest.mark.parametrize("cmd,conta", [
    ("python3 -m pytest testes -q", True), ("npm test", True), ("cargo build", True),
    ("python3 app.py", True), ("./gradlew assembleDebug", True), ("ruff check .", True),
    ("cat app.py", False), ("rg soma", False), ("ls -la", False), ("git diff", False),
])
def test_o_que_conta_como_verificacao(cmd, conta):
    assert tc.e_verificacao(cmd) is conta


def test_portao_cobra_teste_plano_e_revisao_e_libera_depois():
    t = "portao1"
    tc._turnos.pop(t, None)
    assert tc.mensagem_de_cobranca(t) is None                     # nada editado: livre
    tc.atualizar_plano(t, [{"passo": "editar", "estado": "concluido"},
                           {"passo": "testar", "estado": "em_andamento"}])
    tc.registrar_edicao(t, ["/x/app.py"], ponto="p1", raiz="/x")
    msg = tc.mensagem_de_cobranca(t)
    assert "não rodou nada que teste" in msg and "plano" in msg and "revisar_mudancas" in msg
    tc.registrar_comando(t, "cat app.py", True, True)            # leitura não conta
    assert "não rodou nada que teste" in tc.mensagem_de_cobranca(t)
    tc.registrar_comando(t, "python3 -m pytest -q", True, True)
    tc.atualizar_plano(t, [{"passo": "editar", "estado": "concluido"},
                           {"passo": "testar", "estado": "concluido"}])
    tc.registrar_revisao(t)
    assert tc.mensagem_de_cobranca(t) is None


def test_edicao_depois_do_teste_exige_testar_de_novo():
    t = "portao2"
    tc._turnos.pop(t, None)
    tc.registrar_edicao(t, ["/x/a.py"])
    tc.registrar_comando(t, "pytest", True, True)
    assert tc.pendencias(t) == []
    tc.registrar_edicao(t, ["/x/a.py"])
    assert any("não rodou" in p for p in tc.pendencias(t))


def test_portao_desiste_depois_de_3_cobrancas_mas_avisa():
    t = "portao3"
    tc._turnos.pop(t, None)
    tc.registrar_edicao(t, ["/x/a.py"])
    for _ in range(3):
        assert tc.mensagem_de_cobranca(t)
    assert tc.mensagem_de_cobranca(t) is None
    ressalva = tc.ressalva_final(t)
    assert "Ainda não verificado" in ressalva
    assert "_" not in ressalva and "conclua" not in ressalva


def test_editar_so_texto_nao_exige_teste():
    t = "portao4"
    tc._turnos.pop(t, None)
    tc.registrar_edicao(t, ["/x/notas.md", "/x/config.ini"])
    assert tc.pendencias(t) == []


@pytest.mark.parametrize("texto,codigo", [
    ("refatora o modelo.py pra separar o laço", True),
    ("tem um bug no player quando pula a música", True),
    ("roda os testes e corrige o que falhar", True),
    ("liga a luz do quarto", False), ("toca O Mors", False),
])
def test_detecta_pedido_de_codigo(texto, codigo):
    assert tc.parece_tarefa_de_codigo(texto) is codigo


# ── Ferramentas ligadas ──

def test_ferramenta_aplicar_patch_cria_ponto_e_registra_edicao(repo, monkeypatch):
    import ferramentas
    turno = "ferr1"
    tc._turnos.pop(turno, None)
    r = ferramentas._aplicar_patch("""*** Begin Patch
*** Update File: app.py
-    return a + b
+    return int(a) + int(b)
*** End Patch""", str(repo), turno)
    assert "Patch aplicado" in r
    t = tc.turno(turno)
    assert t.codigo_editado and t.pontos
    ident = next(iter(t.pontos.values()))
    assert "int(a)" in pr.diff(ident, str(repo))
    revisao = ferramentas._revisar_mudancas(str(repo), turno)
    assert "int(a) + int(b)" in revisao.texto and t.diff_revisado


def test_ferramenta_patch_recusado_nao_cria_mudanca(repo):
    import ferramentas
    r = ferramentas._aplicar_patch("*** Begin Patch\n*** Update File: app.py\n-nada\n+x\n*** End Patch",
                                   str(repo), "ferr2")
    assert not r.ok and "Nada foi alterado" in r.texto
    assert (repo / "app.py").read_text() == "def soma(a, b):\n    return a + b\n"


def test_terminal_registra_verificacao_no_turno(monkeypatch):
    import ferramentas, terminal, permissoes
    monkeypatch.setattr(permissoes, "sandbox_disponivel", lambda: False)
    turno = "ferr3"
    tc._turnos.pop(turno, None)
    tc.registrar_edicao(turno, ["/x/a.py"])
    ctx = {"dono_confirmado": True, "pedido_explicito": True, "turno_id": turno,
           "autorizar_pedido": lambda *a: True}
    ferramentas.executar_estruturado("executar_terminal", {"comando": "python3 -c 'print(1)'"}, contexto=ctx)
    assert tc.turno(turno).verificado_depois_da_edicao
