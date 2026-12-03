"""O navegador interno não pode se anunciar como robô para os sites."""

import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SINAIS = """() => ({
  ua: navigator.userAgent,
  webdriver: navigator.webdriver,
  plugins: navigator.plugins.length,
  chrome: typeof window.chrome,
  marcas: (navigator.userAgentData?.brands || []).map(b => b.brand).join('|'),
  tz: Intl.DateTimeFormat().resolvedOptions().timeZone,
  idioma: navigator.language,
})"""


def test_lancamento_sem_marcas_de_automacao():
    import navegador_interno
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            contexto = navegador_interno._lancar_contexto(playwright, Path(tempfile.mkdtemp()))
        except Exception as exc:
            pytest.skip(f"Chromium Playwright indisponível: {exc}")
        try:
            pagina = contexto.pages[0] if contexto.pages else contexto.new_page()
            pagina.goto("about:blank")
            s = pagina.evaluate(SINAIS)
            assert "Headless" not in s["ua"], s
            assert "Chrome/" in s["ua"], s
            assert s["webdriver"] is False, s
            assert s["plugins"] > 0, s
            assert s["chrome"] == "object", s
            assert "Headless" not in s["marcas"], s
            assert s["tz"] == "America/Sao_Paulo", s
            assert s["idioma"].startswith("pt"), s
            # O redimensionamento que o painel pede precisa valer de verdade.
            pagina.set_viewport_size({"width": 1100, "height": 900})
            assert pagina.evaluate("[innerWidth, innerHeight]") == [1100, 900]
        finally:
            contexto.close()


def test_user_agent_limpo_tira_headless():
    import navegador_interno
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        ua = navegador_interno._user_agent_limpo(playwright.chromium.executable_path)
    if ua is None:
        pytest.skip("Chromium completo não instalado")
    assert "Headless" not in ua and ua.endswith("Safari/537.36")
    assert ".0.0.0 Safari" in ua


def test_windows_le_versao_sem_abrir_chrome(monkeypatch, tmp_path):
    import os
    import subprocess
    import navegador_interno

    monkeypatch.setattr(navegador_interno, "os", SimpleNamespace(name="nt", listdir=os.listdir,
                                                               path=os.path))
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("chrome.exe foi executado"))
    executavel = str(tmp_path / "chrome.exe")
    assert navegador_interno._user_agent_limpo(executavel) is None
    (tmp_path / "149.0.7827.70.manifest").touch()
    ua = navegador_interno._user_agent_limpo(executavel)
    assert "Windows NT 10.0" in ua and "Chrome/149.0.0.0" in ua


def test_reserva_quando_chromium_completo_falha(monkeypatch):
    import navegador_interno

    chamadas = []

    class Falso:
        executable_path = "/nao/existe"

        def launch_persistent_context(self, perfil, **kw):
            chamadas.append(kw)
            if kw.get("executable_path"):
                raise RuntimeError("chromium completo quebrado")
            return "contexto-reserva"

    class PW:
        chromium = Falso()

    # Sem Chromium completo em lugar nenhum: vai direto pro shell.
    monkeypatch.setattr(navegador_interno, "_chromium_completo", lambda p: None)
    assert navegador_interno._lancar_contexto(PW(), Path("/tmp/x")) == "contexto-reserva"
    assert len(chamadas) == 1 and "executable_path" not in chamadas[0]
    assert "--enable-automation" in chamadas[0]["ignore_default_args"]
    # Completo existe mas falha ao abrir: tenta e cai pro shell.
    chamadas.clear()
    monkeypatch.setattr(navegador_interno, "_chromium_completo", lambda p: "/bin/true")
    monkeypatch.setattr(navegador_interno, "_user_agent_limpo", lambda e: None)
    assert navegador_interno._lancar_contexto(PW(), Path("/tmp/x")) == "contexto-reserva"
    assert chamadas[0]["executable_path"] == "/bin/true"
    assert "executable_path" not in chamadas[1]


def test_acha_chromium_completo_no_cache_quando_pacote_so_tem_shell(tmp_path, monkeypatch):
    import navegador_interno

    monkeypatch.setattr(navegador_interno.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(navegador_interno, "os", SimpleNamespace(
        name="posix", path=navegador_interno.os.path))
    chrome = tmp_path / ".cache/ms-playwright/chromium-1223/chrome-linux64/chrome"
    chrome.parent.mkdir(parents=True)
    chrome.write_text("")
    pacote = "/opt/Emily/_internal/playwright-browsers/chromium-1223/chrome-linux64/chrome"
    assert navegador_interno._chromium_completo(pacote) == str(chrome)
    assert navegador_interno._chromium_completo("/x/chromium-9999/chrome") is None
