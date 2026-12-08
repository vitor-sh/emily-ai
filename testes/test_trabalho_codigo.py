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
    ("rg pytest", False), ("Write-Output 'npm test'", False), ("pytest; echo ok", False),
    ("python -m pytest | Tee-Object teste.log", False),
    ("py -3.13 -m pytest", True), ("npm.cmd run lint", True),
    ("py -B -m unittest -v", True), ("py -3.13 -B -I -m unittest", True),
    ("python -X utf8 -B agenda_cli.py exemplo.json", True),
    ("@'\nassert 1 + 1 == 2\n'@ | py -B -X utf8 -", True),
    ("@'\nassert False\n'@ | py -B -; Write-Output ok", False),
    ("@'\nassert False\n'@ | py -B - | Out-Null", False),
    ("@\"\nassert False\n\"@ | py -B -", False),
    ("py -B -m unittest; Write-Output ok", False),
    ("python -c 'print(1); print(2)'", True),
    (r'& ".venv\Scripts\python.exe" -m pytest', True),
    ("python -m pytest --collect-only", False), ("python -m pip install pasta.py", False),
])
def test_o_que_conta_como_verificacao(cmd, conta):
    assert tc.e_verificacao(cmd) is conta


def test_terminal_registra_py_b_e_orienta_separar_comandos(monkeypatch, tmp_path):
    import ferramentas
    import terminal

    ident = "validacao-terminal-composta"
    tc.registrar_edicao(ident, [str(tmp_path / 'agenda.py')], raiz=str(tmp_path))

    def simular_terminal(*args, **kw):
        if callback := kw.get('ao_resultado'):
            callback(0)
        return "Código de saída: 0\nTempo: 0s\nSaída:\nOK", True

    monkeypatch.setattr(terminal, 'executar', simular_terminal)
    agrupado = ferramentas._executar_terminal("py -B -m unittest -v; Write-Output ok", turno=ident, pasta=str(tmp_path))
    assert "uma chamada própria" in agrupado.texto
    assert not tc.turno(ident).verificado_depois_da_edicao
    separado = ferramentas._executar_terminal("py -B -m unittest -v", turno=ident, pasta=str(tmp_path))
    assert separado.ok and tc.turno(ident).verificado_depois_da_edicao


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


def test_portao_limita_cobrancas_sem_esquecer_pendencia():
    t = "portao3"
    tc._turnos.pop(t, None)
    tc.registrar_edicao(t, ["/x/a.py"])
    for _ in range(3):
        assert tc.mensagem_de_cobranca(t)
    assert tc.mensagem_de_cobranca(t) is None
    assert any("não rodou" in p for p in tc.pendencias(t))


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
    ferramentas.executar_estruturado("executar_terminal", {"comando": "python -c 'print(1)'"}, contexto=ctx)
    assert tc.turno(turno).verificado_depois_da_edicao


def test_inspecao_do_projeto_respeita_escopo_e_override(repo):
    from programacao_ambiente import inspecionar_projeto

    sub = repo / "src" / "modulo"
    sub.mkdir(parents=True)
    (repo / "AGENTS.md").write_text("guia da raiz", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[tool.pytest.ini_options]", encoding="utf-8")
    (sub / "AGENTS.md").write_text("guia antigo", encoding="utf-8")
    (sub / "AGENTS.override.md").write_text("guia do modulo", encoding="utf-8")
    arquivo = sub / "codigo.py"
    arquivo.touch()

    dados = inspecionar_projeto(str(arquivo))
    assert dados["raiz"] == str(repo.resolve())
    assert dados["pasta"] == str(sub.resolve())
    assert [item["texto"] for item in dados["guias"]] == ["guia da raiz", "guia do modulo"]
    assert str(repo / "pyproject.toml") in dados["manifestos_e_documentos"]
    assert "codigo.py" in dados["entradas"] and not dados["entradas_truncadas"]


def test_tentativa_de_edicao_e_patch_identico_nao_invalidam_teste(repo, monkeypatch):
    import edicao_arquivos
    import ferramentas

    turno = "sem-mudanca"
    arquivo = repo / "app.py"
    tc.registrar_edicao(turno, [str(arquivo)])
    tc.registrar_comando(turno, "pytest", True, True)
    sem_mudanca = ferramentas._editar_arquivo(str(arquivo), "    return a + b", "    return a + b",
                                             turno=turno)
    assert sem_mudanca.ok and not sem_mudanca.mudou
    patch = "*** Begin Patch\n*** Update File: app.py\n-    return a + b\n+    return a + b\n*** End Patch"
    sem_mudanca = ferramentas._aplicar_patch(patch, str(repo), turno)
    assert sem_mudanca.ok and not sem_mudanca.mudou

    def falhar(*args):
        raise OSError("gravação falhou")

    monkeypatch.setattr(edicao_arquivos.os, "replace", falhar)
    recusa = ferramentas._editar_arquivo(str(arquivo), "    return a + b", "    return a - b", turno=turno)
    assert not recusa.ok
    assert tc.turno(turno).verificado_depois_da_edicao


def test_revisar_pasta_so_vale_para_aquela_pasta():
    turno = "duas-raizes"
    tc.registrar_edicao(turno, ["a.py"], "ponto-a", "a")
    tc.registrar_edicao(turno, ["b.py"], "ponto-b", "b")
    tc.registrar_revisao(turno, ["a"])
    assert not tc.turno(turno).diff_revisado
    tc.registrar_revisao(turno, ["b"])
    assert tc.turno(turno).diff_revisado


def test_processo_antigo_nao_aprova_edicao_nova_e_pode_ser_acompanhado(tmp_path):
    import re
    import sys

    import ferramentas
    import processos
    from laco_ferramentas import Motor
    from llm import ChamadaFerramenta

    turno = "teste-em-segundo-plano"
    caminho = tmp_path / "modulo.py"
    tc.registrar_edicao(turno, [caminho], raiz=str(tmp_path))
    callback = tc.observar_verificacao(turno, "python -m pytest", str(tmp_path))
    texto, ok, terminou, _ = processos.rodar(
        [sys.executable, "-c", "import time; time.sleep(1.3)"], "teste",
        esperar_ms=250, ao_resultado=callback)
    assert ok and not terminou

    sessao = int(re.search(r"sessao_id: (\d+)", texto)[1])
    motor = Motor(ferramentas.esquemas(), contexto_execucao={"pedido_explicito": True, "turno_id": turno})
    argumentos = '{"sessao_id": %d, "esperar_ms": 250}' % sessao
    tc.registrar_edicao(turno, [caminho], raiz=str(tmp_path))

    for i in range(7):
        execucao = motor.executar([ChamadaFerramenta(f"read-{i}", "processo_ler", argumentos)])[0]
        assert not execucao.repetida
        if execucao.resultado.texto.startswith("Código de saída:"):
            break
    assert execucao.resultado.texto.startswith("Código de saída: 0")
    assert not tc.turno(turno).verificado_depois_da_edicao
    novo = tc.observar_verificacao(turno, "python -m pytest", str(tmp_path))
    _, ok, terminou, _ = processos.rodar([sys.executable, "-c", "pass"], "teste", ao_resultado=novo)
    assert ok and terminou and tc.turno(turno).verificado_depois_da_edicao


def test_confirmacao_terminal_nao_troca_pasta(tmp_path, monkeypatch):
    import permissoes
    import terminal

    comando = "comando-que-precisa-confirmar"
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    monkeypatch.setattr(permissoes, "decidir_comando",
                        lambda cmd: permissoes.Decisao(permissoes.PERGUNTAR, motivo="teste"))
    monkeypatch.setattr(terminal, "_rodar_shell", lambda *_args, **opts: (opts["pasta"], True))
    try:
        assert not terminal.executar(comando, pasta=str(a))[1]
        assert not terminal.executar(comando, confirmado=True, pasta=str(b))[1]
        assert terminal.executar(comando, confirmado=True, pasta=str(a)) == (str(a), True)
    finally:
        terminal.descartar_pendente()


def test_ferramenta_de_sessao_registra_edicao_no_turno(monkeypatch):
    import ferramentas
    import programacao_sessao

    id_sessao = "a" * 32
    monkeypatch.setattr(ferramentas, "_programar_pela_oracle", lambda: False)
    monkeypatch.setattr(programacao_sessao, "execute",
                        lambda op, args, progress=None: {"ok": True, "revisao": "nova"})
    turno = "ferramenta-sessao"
    r = ferramentas.executar_estruturado("programacao_editar", {
        "sessao": id_sessao, "arquivo": "a.py", "buscar": "a", "substituir": "b",
    }, contexto={"turno_id": turno, "dono_confirmado": True, "pedido_explicito": True})
    assert r.ok, r.texto
    assert tc.sessoes_editadas(turno) == {id_sessao: False}
    assert any(id_sessao in pendencia for pendencia in tc.pendencias(turno))


def test_mesa_de_codigo_oferece_inspecao_e_sessao_sem_busca():
    import mesa_ferramentas

    geral = mesa_ferramentas.mesa_geral()
    codigo = mesa_ferramentas.mesa_geral(extras_base=mesa_ferramentas.ENTRADA_PROGRAMACAO)
    geral_nomes = {schema["function"]["name"] for schema in geral.esquemas()}
    codigo_nomes = {schema["function"]["name"] for schema in codigo.esquemas()}
    esperado = {"inspecionar_projeto", "programacao_iniciar", "programacao_status"}
    assert esperado <= codigo_nomes
    assert not esperado & geral_nomes


def test_fim_de_codigo_local_exige_revisao_e_respeita_entregas_adicionais(tmp_path):
    turno = "fim-local-verificado"
    raiz = str(tmp_path)
    tc.registrar_edicao(turno, [tmp_path / "app.py"], "restauracao", raiz)
    pedido = "Corrija o cálculo. Trabalhe no projeto de exemplo, sem instalar dependências, rede ou commit."
    assert not tc.verificacao_local_concluida(turno, pedido)
    tc.registrar_comando(turno, "python -m unittest", True, True, pasta=tmp_path)
    tc.registrar_revisao(turno, [raiz])
    assert tc.verificacao_local_concluida(turno, pedido)
    assert not tc.verificacao_local_concluida(turno, pedido + " Publique também no GitHub.")
    assert not tc.verificacao_local_concluida(turno, "Corrija o código sem erros e publique a release.")


def test_trabalho_documental_verificado_pode_concluir_e_deixa_ponto_de_retomada(tmp_path):
    ident = "documentacao-local-verificada"
    arquivo = tmp_path / "README.md"
    tc.registrar_edicao(ident, [arquivo], "ponto", str(tmp_path))
    assert tc.pendencias(ident) == []
    assert tc.evidencia_local(ident)["arquivos_editados"] == [str(arquivo)]

    retomado = "documentacao-local-retomada"
    tc.restaurar_evidencia_local(retomado, tc.evidencia_local(ident))
    assert not tc.revisao_local_confirmada(retomado)
    tc.registrar_comando(retomado, "python -B agenda_cli.py exemplo.json --json", True, True, pasta=tmp_path)
    tc.registrar_revisao(retomado, [str(tmp_path)])
    assert tc.verificacao_local_concluida(retomado, "Atualize o README e confira o exemplo.")


def test_busca_direta_pagina_preserva_escopo_e_respeita_git(tmp_path):
    import subprocess
    from programacao_ambiente import buscar_no_projeto

    raiz = tmp_path / "pasta com espaços"
    raiz.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=raiz, check=True)
    (raiz / ".gitignore").write_text("ignorado.py\n", encoding="utf-8")
    (raiz / "ignorado.py").write_text("DESTAQUE\n", encoding="utf-8")
    (raiz / "a.py").write_text("linha inicial\ndestaque um\nDESTAQUE dois\n", encoding="utf-8")
    (raiz / "b.js").write_text("destaque fora do filtro\n", encoding="utf-8")
    outra = tmp_path / "vinzinho.py"
    outra.write_text("destaque\n", encoding="utf-8")

    pagina = buscar_no_projeto(str(raiz), "destaque", "*.py", limite=1)
    assert pagina["resultados"] == [{"arquivo":"a.py", "linha":2, "trecho":"destaque um"}]
    assert pagina["proximo"] == 1
    segunda = buscar_no_projeto(str(raiz), "destaque", "*.py", inicio=1)
    assert segunda["resultados"] == [{"arquivo":"a.py", "linha":3, "trecho":"DESTAQUE dois"}]
    assert segunda["proximo"] is None
    literal = buscar_no_projeto(str(raiz), "DESTAQUE", "*.py", distinguir_maiusculas=True)
    assert literal["resultados"] == segunda["resultados"]


def test_leitura_em_lote_retorna_sucessos_e_erros_na_ordem(tmp_path):
    import json
    import ferramentas

    arquivo = tmp_path / "modulo.py"
    arquivo.write_text("primeira\nsegunda\nterceira\n", encoding="utf-8")
    r = ferramentas.executar_estruturado("ler_arquivos", {"trechos": [
        {"caminho": str(arquivo), "inicio": 2, "linhas": 1},
        {"caminho": str(tmp_path / "ausente.py")},
        {"caminho": str(arquivo), "inicio": 3},
    ]})
    assert r.ok and not r.mudou
    a, b, c = json.loads(r.texto)["trechos"]
    assert a["ok"] and "2  segunda" in a["texto"] and "primeira" not in a["texto"]
    assert not b["ok"] and "ausente.py" in b["texto"]
    assert c["ok"] and "3  terceira" in c["texto"]
