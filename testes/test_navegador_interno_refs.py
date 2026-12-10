"""Mapa de elementos com refs: JS_SNAPSHOT numa página real e a ponte em ferramentas.py."""
import sys
import types

import pytest

import navegador_interno

HTML = """
<html><body>
  <button id="b" onclick="document.title='clicou'">Entrar</button>
  <input id="campo" placeholder="Seu nome">
  <a href="https://example.com/x">Saiba mais</a>
  <button style="display:none">Oculto</button>
</body></html>
"""


def _pagina(p):
    try:
        navegador = p.chromium.launch(headless=True)
    except Exception as erro:  # Chromium não instalado no ambiente
        pytest.skip(f"Chromium indisponível: {erro}")
    return navegador, navegador.new_page()


def test_snapshot_marca_refs_e_age_por_ref():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        navegador, pagina = _pagina(p)
        pagina.set_content(HTML)
        mapa = pagina.evaluate(navegador_interno.JS_SNAPSHOT, 200)
        elementos = mapa["elementos"]
        nomes = {e["nome"]: e for e in elementos}
        assert "Entrar" in nomes and "Saiba mais" in nomes
        assert "Oculto" not in nomes
        assert nomes["Saiba mais"]["href"].startswith("https://example.com")
        # As refs não ficam gravadas no DOM: a página não vê nem apaga.
        assert pagina.locator("[data-emily-ref]").count() == 0
        campo = next(e for e in elementos if e["tag"] == "input")
        navegador_interno._elemento_da_ref(pagina, campo["ref"]).fill("Vitor")
        assert pagina.locator("#campo").input_value() == "Vitor"
        navegador_interno._elemento_da_ref(pagina, nomes["Entrar"]["ref"]).click()
        assert pagina.title() == "clicou"
        # Um novo mapa mantém a mesma ref para o mesmo elemento.
        segundo = pagina.evaluate(navegador_interno.JS_SNAPSHOT, 200)["elementos"]
        assert [e["ref"] for e in segundo] == [e["ref"] for e in elementos]
        navegador.close()


def test_ref_de_pagina_anterior_e_recusada_com_aviso():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        navegador, pagina = _pagina(p)
        pagina.set_content(HTML)
        ref = pagina.evaluate(navegador_interno.JS_SNAPSHOT, 200)["elementos"][0]["ref"]
        pagina.set_content(HTML)  # documento novo, como uma navegação
        with pytest.raises(navegador_interno.ErroNavegador, match="página anterior|mapa"):
            navegador_interno._elemento_da_ref(pagina, ref)
        pagina.evaluate(navegador_interno.JS_SNAPSHOT, 200)
        with pytest.raises(navegador_interno.ErroNavegador, match="não existe mais"):
            navegador_interno._elemento_da_ref(pagina, 999)
        navegador.close()


COBERTO = """
<html><body>
  <a id="link" href="#x" onclick="document.title='foi'">Four Shades</a>
  <div id="banner" style="position:fixed;inset:0;background:rgba(0,0,0,.5)">
    <button onclick="banner.remove()">I Accept</button></div>
  <form id="f"><button type="button" aria-label="Pesquisar" onclick="q.style.display='inline'">lupa</button>
    <input id="q" name="search" type="search" style="display:none"></form>
  <input type="password" name="senha" value="segredo">
  <div id="host"></div>
  <script>host.attachShadow({mode:'open'}).innerHTML='<button>No shadow</button>'</script>
</body></html>
"""


def test_clique_coberto_por_banner_diz_quem_cobre():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        navegador, pagina = _pagina(p)
        pagina.set_content(COBERTO)
        link = pagina.locator("#link").element_handle()
        with pytest.raises(navegador_interno.ErroNavegador, match="coberto por (div#banner|button \"I Accept\")"):
            navegador_interno._preparar_clique(pagina, link)
        pagina.evaluate("banner.remove()")
        acerto = navegador_interno._preparar_clique(pagina, link)
        assert acerto["estado"] == "livre"
        navegador_interno._clicar_acertado(pagina, link, acerto)
        assert pagina.title() == "foi"
        navegador.close()


def test_campo_escondido_atras_da_lupa_e_aberto_antes_de_preencher():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        navegador, pagina = _pagina(p)
        pagina.set_content(COBERTO)
        pagina.evaluate("banner.remove()")
        campo = navegador_interno._campo_do_seletor(pagina, 'input[name="search"]')
        navegador_interno._preencher(pagina, campo, "HoYoverse")
        assert pagina.locator("#q").input_value() == "HoYoverse"
        navegador.close()


def test_mapa_ve_shadow_dom_e_esconde_senha():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        navegador, pagina = _pagina(p)
        pagina.set_content(COBERTO)
        elementos = pagina.evaluate(navegador_interno.JS_SNAPSHOT, 200)["elementos"]
        shadow = [e for e in elementos if e["nome"] == "No shadow"]
        assert shadow and shadow[0]["dentro"] == "shadow"
        senha = next(e for e in elementos if e.get("tipo") == "password")
        assert senha["valor"] == "<oculto>"
        navegador.close()


def test_ferramenta_mapa_e_refs(monkeypatch):
    import ferramentas
    chamadas = []

    def comando(op, *args):
        chamadas.append((op, args))
        if op == "snapshot":
            return {"ok": True, "titulo": "Teste", "url": "https://t",
                    "elementos": [{"ref": 1, "tag": "button", "nome": "Entrar"},
                                  {"ref": 2, "tag": "input", "tipo": "text", "nome": "Seu nome",
                                   "fora_da_tela": True}]}
        return {"ok": True}

    monkeypatch.setattr(navegador_interno, "comando", comando)
    monkeypatch.setattr(ferramentas, "_navegador_interno_resultado", lambda r, **k: r)

    texto = str(ferramentas._navegador_interno_interagir("mapa"))
    assert "valor=" not in texto
    assert '[1] button "Entrar"' in texto
    assert "[2] input (text)" in texto and "[fora da tela]" in texto

    ferramentas._navegador_interno_interagir("clicar_ref", alvo="[1]")
    ferramentas._navegador_interno_interagir("preencher_ref", alvo="2", valor="Vitor")
    assert ("clicar_ref", (1,)) in chamadas
    assert ("preencher_ref", (2, "Vitor")) in chamadas

    recusa = str(ferramentas._navegador_interno_interagir("clicar_ref", alvo="botão"))
    assert "ref" in recusa


def _motor():
    import laco_ferramentas
    return laco_ferramentas.Motor(catalogo=[], contexto_execucao={})


def _chamada(nome, args, i):
    import json
    import llm
    return llm.ChamadaFerramenta(id=f"c{i}", nome=nome, argumentos=json.dumps(args))


def test_mapa_em_outra_pagina_nao_e_recusado_como_repeticao(monkeypatch):
    """O bug da Wikipédia: abrir outra página não liberava um novo mapa."""
    import ferramentas
    import laco_ferramentas
    urls = iter(["https://fandom/Four_Shades", "https://pt.wikipedia.org/wiki/Genshin"])
    atual = {"url": next(urls)}
    monkeypatch.setattr(navegador_interno, "url_atual", lambda: atual["url"])
    monkeypatch.setitem(ferramentas.CATALOGO, "navegador_interno_interagir",
                        ferramentas.CATALOGO["navegador_interno_interagir"])
    motor = _motor()
    assert motor._barrar_repetida(_chamada("navegador_interno_interagir", {"acao": "mapa"}, 1)) is None
    # Mesma página, mesmo mapa: recusado.
    assert motor._barrar_repetida(_chamada("navegador_interno_interagir", {"acao": "mapa"}, 2)) is not None
    # Outra página (aberta por URL, sem a revisão do motor avançar): liberado.
    atual["url"] = next(urls)
    assert motor._barrar_repetida(_chamada("navegador_interno_interagir", {"acao": "mapa"}, 3)) is None


def test_clique_sem_mudanca_ainda_libera_novo_mapa(monkeypatch):
    import ferramentas
    import laco_ferramentas
    monkeypatch.setattr(navegador_interno, "url_atual", lambda: "https://mesma")
    motor = _motor()
    mapa = _chamada("navegador_interno_interagir", {"acao": "mapa"}, 1)
    assert motor._barrar_repetida(mapa) is None
    clique = _chamada("navegador_interno_interagir", {"acao": "clicar_texto", "alvo": "I Accept"}, 2)
    motor._registrar_resultado(clique, laco_ferramentas.Execucao(
        nome=clique.nome, id_chamada=clique.id, argumentos=clique.args(),
        resultado=ferramentas.ResultadoFerramenta("ok", ok=True, mudou=False)))
    assert motor._barrar_repetida(_chamada("navegador_interno_interagir", {"acao": "mapa"}, 3)) is None


def test_analise_da_captura_e_tecnica_e_recebe_o_contexto(monkeypatch):
    """O bug da captura: a análise julgava a página com a conversa inteira e prometia ações."""
    import ferramentas
    import modelo
    monkeypatch.setattr(navegador_interno, "comando", lambda op, *a, **k: {
        "ok": True, "imagem": "eA==", "largura": 800, "altura": 600,
        "titulo": "Genshin Impact – Wikipédia", "url": "https://pt.wikipedia.org/wiki/Genshin_Impact"})
    pedidos = {}
    monkeypatch.setattr(modelo, "analisar_imagem_arquivo",
                        lambda imgs, pergunta, contexto="": pedidos.update(p=pergunta, c=contexto) or "Página da Wikipédia")
    monkeypatch.setattr(modelo, "analisar_tela_com_pergunta",
                        lambda *a, **k: pytest.fail("não use a análise com personalidade"))
    r = ferramentas._navegador_interno_ver("A página carregou?", contexto_tarefa="segundo site do teste")
    assert r.ok and "Wikipédia" in r.texto
    assert "pt.wikipedia.org" in pedidos["c"] and "segundo site do teste" in pedidos["c"]
    assert "Não julgue" in pedidos["c"]


def test_voltar_pula_pagina_que_so_redireciona():
    """Wikipédia: index.php?search= redireciona; voltar parecia não fazer nada."""
    import http.server, threading, functools, tempfile, pathlib
    sync_api = pytest.importorskip("playwright.sync_api")
    pasta = pathlib.Path(tempfile.mkdtemp())
    (pasta / "artigo.html").write_text("<title>Artigo</title>", encoding="utf-8")
    (pasta / "busca.html").write_text("<title>busca</title><script>setTimeout(()=>location.href='resultado.html',30)</script>", encoding="utf-8")
    (pasta / "resultado.html").write_text("<title>Resultados</title>", encoding="utf-8")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(
        http.server.SimpleHTTPRequestHandler, directory=str(pasta)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/"
    try:
        with sync_api.sync_playwright() as p:
            try:
                contexto = p.chromium.launch_persistent_context(tempfile.mkdtemp(), headless=True)
            except Exception as erro:
                pytest.skip(f"Chromium indisponível: {erro}")
            pagina = contexto.pages[0]
            pagina.goto(base + "artigo.html")
            pagina.goto(base + "busca.html?search=Teyvat")
            pagina.wait_for_url("**/resultado.html")
            navegador_interno._navegar_historico(contexto, pagina, -1)
            assert pagina.title() == "Artigo"
            navegador_interno._navegar_historico(contexto, pagina, 1)
            assert pagina.title() in {"Resultados", "busca"}
            contexto.close()
    finally:
        srv.shutdown()
