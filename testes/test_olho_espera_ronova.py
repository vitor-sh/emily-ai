"""Confere no navegador que o olho da Ronova no indicador "Pensando" fica centrado
na linha do texto e não invade o rótulo."""
from pathlib import Path

from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parent.parent / "web"

HTML = """<!doctype html><html data-tema="ronova"><head>
<link rel="stylesheet" href="estilo.css"><link rel="stylesheet" href="tema-ronova.css">
<link rel="stylesheet" href="tema-ronova-olhos.css">
<script src="tema-ronova.js"></script></head><body>
<div id="fluxo-in"><div id="digitando" class="progresso trabalhando indicador-espera" role="status">
<div class="progresso-topo"><span class="progresso-historico">
<span class="progresso-icone-simbolo" aria-hidden="true"><svg class="ico"></svg></span>
<span class="progresso-rot">Pensando</span></span></div></div></div></body></html>"""


def test_olho_espera_centrado_e_sem_sobrepor_texto(tmp_path):
    pagina_html = WEB / "_teste_olho_espera.html"
    pagina_html.write_text(HTML, encoding="utf-8")
    try:
        with sync_playwright() as p:
            nav = p.chromium.launch()
            pg = nav.new_page()
            pg.goto(pagina_html.as_uri())
            # O script fica no <head>: com o body pronto, o tema povoa os olhos como no app.
            pg.evaluate("() => window.OlhosRonova.sincronizar(true)")
            pg.wait_for_selector(".indicador-espera .olho-espera", state="attached", timeout=5000)
            pg.wait_for_timeout(1200)  # deixa a animação de abertura terminar
            m = pg.evaluate("""() => {
                const r = e => document.querySelector(e).getBoundingClientRect();
                const o = r('.indicador-espera .olho-espera'), t = r('.indicador-espera .progresso-rot');
                return { oTop: o.top, oBot: o.bottom, oRight: o.right, oW: o.width, oH: o.height,
                         tTop: t.top, tBot: t.bottom, tLeft: t.left };
            }""")
            pg.screenshot(path=str(tmp_path / "olho.png"))
            nav.close()
    finally:
        pagina_html.unlink(missing_ok=True)

    assert m["oW"] > 20 and m["oH"] > 8, m
    centro_olho = (m["oTop"] + m["oBot"]) / 2
    centro_texto = (m["tTop"] + m["tBot"]) / 2
    assert abs(centro_olho - centro_texto) <= 1.5, m
    assert m["oRight"] <= m["tLeft"], m
