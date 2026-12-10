"""Regras da instalação local (09/12): instalar para testar, publicar só quando pedir.

Rodar: veja WINDOWS.md, seção "Testes".
"""
import json

import instalacao_local as il
import politica_agente
import programacao_sessao
import trabalho_codigo


def _sessao(tmp_path, arquivos):
    folder = tmp_path / "sessao"
    for nome, (original, novo) in arquivos.items():
        for parte, conteudo in (("originals", original), ("workspace", novo)):
            if conteudo is None:
                continue
            alvo = folder / parte / nome
            alvo.parent.mkdir(parents=True, exist_ok=True)
            alvo.write_text(conteudo, encoding="utf-8")
    data = {"id": "abc", "aplicacao": {"arquivos": list(arquivos), "reiniciar_pc": False}}
    internal = tmp_path / "_internal"
    override = internal / ".emily-python-local" / "1.0"
    override.mkdir(parents=True)
    return folder, data, internal, override


def test_mescla_sobre_override_e_faz_backup(tmp_path):
    folder, data, internal, override = _sessao(tmp_path, {
        "modulo.py": ("a = 1\nb = 2\nc = 3\n", "a = 1\nb = 20\nc = 3\n"),
        "testes/test_x.py": (None, "def test(): pass\n"),
    })
    (override / "modulo.py").write_text("a = 1\nb = 2\nc = 3\nlocal = True\n", encoding="utf-8")
    r = il.instalar(folder, data, internal, override,
                    embutido=lambda m: None, ensaiar=lambda py, o: None)
    assert r["ok"] and r["instalados"] == ["modulo.py"] and r["reiniciar"]
    assert (override / "modulo.py").read_text(encoding="utf-8") == "a = 1\nb = 20\nc = 3\nlocal = True\n"
    manifesto = json.loads((tmp_path / "_internal/.emily-python-local" / r["backup"].split("\\")[-1].split("/")[-1] / "instalacao.json").read_text(encoding="utf-8"))
    assert manifesto["arquivos"][0]["backup"]
    il.desfazer(r["backup"])
    assert "b = 2\n" in (override / "modulo.py").read_text(encoding="utf-8")


def test_nao_substitui_modulo_embutido_diferente(tmp_path):
    folder, data, internal, override = _sessao(tmp_path, {
        "ferramentas.py": ("def f(): return 1\n", "def f(): return 2\n"),
    })
    embutido = compile("def f(): return 1\ndef so_no_exe(): pass\n", "ferramentas.py", "exec")
    r = il.instalar(folder, data, internal, override,
                    embutido=lambda m: embutido, ensaiar=lambda py, o: None)
    assert not r["ok"] and "difere" in r["bloqueios"][0]
    assert not (override / "ferramentas.py").exists()


def test_copia_modulo_embutido_igual_ao_original(tmp_path):
    folder, data, internal, override = _sessao(tmp_path, {
        "nav.py": ("def f(): return 1\n", "def f(): return 2\n"),
        "web/nav.css": (".a{}\n", ".a{}\n.b{}\n"),
    })
    (internal / "web").mkdir()
    (internal / "web/nav.css").write_text(".a{}\n", encoding="utf-8")
    embutido = compile("def f(): return 1\n", "nav.py", "exec")
    r = il.instalar(folder, data, internal, override,
                    embutido=lambda m: embutido, ensaiar=lambda py, o: None)
    assert r["ok"], r
    assert (override / "nav.py").read_text(encoding="utf-8") == "def f(): return 2\n"
    assert (internal / "web/nav.css").read_text(encoding="utf-8") == ".a{}\n.b{}\n"


def test_ensaio_com_falha_nao_grava_nada(tmp_path):
    folder, data, internal, override = _sessao(tmp_path, {"novo.py": (None, "x = 1\n")})

    def falha(py, o):
        raise RuntimeError("ImportError")
    r = il.instalar(folder, data, internal, override, embutido=lambda m: None, ensaiar=falha)
    assert not r["ok"] and not (override / "novo.py").exists()


def test_publicacao_so_quando_o_vitor_pedir():
    texto = politica_agente.PROMPT + politica_agente.CONCLUSAO_POLICY + trabalho_codigo.GUIA_SESSAO
    assert "aplicação/publicação autorizadas" not in texto
    assert "aplicar ou publicar passos" not in texto
    assert "só quando ele pedir" in texto
    definicao = [d for d in programacao_sessao._definicoes() if d[0] == "finalizar_emily"][0]
    assert "Por padrão não publica" in definicao[1]
