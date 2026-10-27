"""Música do tema Ronova num navegador real: restaura o estado salvo no PC e grava ao mexer."""
from __future__ import annotations

from pathlib import Path

import pytest

playwright = pytest.importorskip("playwright.sync_api")

JS = (Path(__file__).resolve().parents[1] / "web" / "tema-ronova.js").read_text(encoding="utf-8")

# Ponte falsa: guarda as chamadas e devolve um estado salvo diferente do padrão.
PONTE = """
window.__chamadas = [];
window.__salvo = { volume: 0.72, mudo: true };
window.tenta = async (m, ...a) => {
  window.__chamadas.push([m, ...a]);
  if (m === 'tema_musica_estado') return window.__salvo;
  if (m === 'tema_musica_definir') { window.__salvo = { volume: a[0], mudo: a[1] }; return true; }
  return null;
};
"""


@pytest.fixture
def pagina():
    with playwright.sync_playwright() as p:
        try:
            nav = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Chromium indisponível: {e}")
        yield abrir(nav, PONTE)
        nav.close()


# O controle de som do tema é injetado na tela inicial (.tela.inicio).
HTML = '<!doctype html><html><body><section class="tela inicio"></section></body></html>'


def abrir(nav, ponte):
    pg = nav.new_page()
    pg.set_content(HTML)
    pg.add_script_tag(content=ponte)
    pg.add_script_tag(content=JS)
    return pg


def test_restaura_volume_e_mudo_salvos(pagina):
    pagina.evaluate("window.OlhosRonova.carregarMusicaSalva()")
    estado = pagina.evaluate("({v: OlhosRonova.musica.volume, m: OlhosRonova.musica.mudo})")
    assert estado == {"v": 0.72, "m": True}
    # Não consulta o PC de novo a cada chamada.
    pagina.evaluate("window.OlhosRonova.carregarMusicaSalva()")
    n = pagina.evaluate("__chamadas.filter(c => c[0] === 'tema_musica_estado').length")
    assert n == 1


def test_mexer_no_controle_grava_no_pc_e_sobrevive_a_reabrir(pagina):
    pagina.evaluate("window.OlhosRonova.carregarMusicaSalva()")
    # Monta o controle real do tema (botão de mudo + slider) e usa ele.
    pagina.evaluate("""() => {
      document.documentElement.dataset.tema = 'ronova';
      OlhosRonova.sincronizar(true);
    }""")
    pagina.wait_for_selector(".tema-som-volume", state="attached", timeout=5000)
    pagina.evaluate("""() => {
      const s = document.querySelector('.tema-som-volume');
      s.value = '40'; s.dispatchEvent(new Event('input'));
    }""")
    pagina.wait_for_function(
        "__chamadas.some(c => c[0] === 'tema_musica_definir' && c[1] === 0.4 && c[2] === false)",
        timeout=3000)
    salvo = pagina.evaluate("__salvo")
    assert salvo == {"volume": 0.4, "mudo": False}

    # Ativa o mudo pelo botão real: também precisa ir pro PC.
    pagina.click(".tema-som-btn")
    pagina.wait_for_function(
        "__chamadas.some(c => c[0] === 'tema_musica_definir' && c[1] === 0.4 && c[2] === true)",
        timeout=3000)
    salvo = pagina.evaluate("__salvo")
    assert salvo == {"volume": 0.4, "mudo": True}

    # "Fecha e abre": página nova (sem storage nem memória), só com o que ficou salvo no PC.
    ponte = PONTE.replace("{ volume: 0.72, mudo: true }", "{ volume: 0.4, mudo: true }")
    nova = abrir(pagina.context.browser, ponte)
    nova.evaluate("window.OlhosRonova.carregarMusicaSalva()")
    estado = nova.evaluate("({v: OlhosRonova.musica.volume, m: OlhosRonova.musica.mudo})")
    assert estado == {"v": 0.4, "m": True}
    nova.evaluate("() => { document.documentElement.dataset.tema = 'ronova'; OlhosRonova.sincronizar(true); }")
    nova.wait_for_selector(".tema-som-volume", state="attached", timeout=5000)
    assert nova.get_attribute(".tema-som-btn", "aria-pressed") == "true"
    assert nova.input_value(".tema-som-volume") == "40"
    nova.close()
