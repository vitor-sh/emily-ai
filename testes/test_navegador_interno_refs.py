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


def test_snapshot_marca_refs_e_age_por_ref():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        try:
            navegador = p.chromium.launch(headless=True)
        except Exception as erro:  # Chromium não instalado no ambiente
            pytest.skip(f"Chromium indisponível: {erro}")
        pagina = navegador.new_page()
        pagina.set_content(HTML)
        elementos = pagina.evaluate(navegador_interno.JS_SNAPSHOT)
        nomes = {e["nome"]: e for e in elementos}
        assert "Entrar" in nomes and "Saiba mais" in nomes
        assert "Oculto" not in nomes
        assert nomes["Saiba mais"]["href"].startswith("https://example.com")
        campo = next(e for e in elementos if e["tag"] == "input")
        pagina.locator(f'[data-emily-ref="{campo["ref"]}"]').fill("Vitor")
        assert pagina.locator("#campo").input_value() == "Vitor"
        pagina.locator(f'[data-emily-ref="{nomes["Entrar"]["ref"]}"]').click()
        assert pagina.title() == "clicou"
        # Um novo mapa não deixa refs antigas duplicadas
        segundo = pagina.evaluate(navegador_interno.JS_SNAPSHOT)
        assert len(segundo) == len(elementos)
        assert pagina.locator("[data-emily-ref]").count() == len(segundo)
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
    assert '[1] button "Entrar"' in texto
    assert "[2] input (text)" in texto and "[fora da tela]" in texto

    ferramentas._navegador_interno_interagir("clicar_ref", alvo="[1]")
    ferramentas._navegador_interno_interagir("preencher_ref", alvo="2", valor="Vitor")
    assert ("clicar_ref", (1,)) in chamadas
    assert ("preencher_ref", (2, "Vitor")) in chamadas

    recusa = str(ferramentas._navegador_interno_interagir("clicar_ref", alvo="botão"))
    assert "ref" in recusa
