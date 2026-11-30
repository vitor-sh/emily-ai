"""Conexão OmniRoute do perfil independente, sem credenciais reais."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import emily_primeiro_inicio as inicio


@pytest.fixture(autouse=True)
def ambiente():
    antes = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(antes)


def test_endpoint_e_modelos_do_omniroute_sao_preservados(tmp_path):
    chamadas = []
    def request(cfg, metodo, rota, corpo=None):
        chamadas.append((cfg, metodo, rota, corpo))
        if metodo == "GET":
            return {"data": [{"id": "kr/claude-sonnet-5"}, {"id": "kr/claude-haiku-4.5"}]}
        return {"choices": [{"message": {"content": "oi"}}]}
    api = inicio.ApiPrimeiroInicio(tmp_path, request=request)
    cfg = {"nome": "Rafa", "provedor": "omniroute", "base": "http://127.0.0.1:20128",
           "chave": "chave-falsa", "modelo": "kr/claude-sonnet-5"}
    assert api.modelos(cfg)["modelos"] == ["kr/claude-haiku-4.5", "kr/claude-sonnet-5"]
    recibo = api.testar(cfg)["recibo"]
    cfg["modelos"] = ["kr/claude-sonnet-5", "kr/claude-haiku-4.5"]
    assert api.concluir(cfg, recibo, True)["ok"]
    salvo = inicio.carregar(tmp_path)
    assert salvo["base"] == "http://127.0.0.1:20128/v1"
    assert salvo["modelos"] == cfg["modelos"]
    inicio.aplicar(tmp_path, salvo)
    env = (tmp_path / "provedor.env").read_text(encoding="utf-8")
    assert "EMILY_PROVEDOR_PUBLICO_NOME=OmniRoute" in env
    assert "EMILY_PROVEDOR_PUBLICO_MODELOS=kr/claude-sonnet-5,kr/claude-haiku-4.5" in env
    assert "chave-falsa" not in env
    assert chamadas[0][0]["base"].endswith("/v1")


def test_llm_le_todos_os_modelos_e_conversa(tmp_path):
    raiz = Path(__file__).resolve().parents[1]
    script = '''
import os
from pathlib import Path
from emily_primeiro_inicio import aplicar
aplicar(Path(os.environ["TEST_PROFILE"]), {"nome":"Rafa", "provedor":"omniroute",
 "base":"http://127.0.0.1:20128", "chave":"chave-falsa", "modelo":"kr/claude-sonnet-5",
 "modelos":["kr/claude-sonnet-5", "kr/claude-haiku-4.5"]})
import llm
assert llm.PROVEDORES_CONFIG["publico"].nome_exibicao == "OmniRoute"
assert [m["id"] for m in llm.modelos_disponiveis()] == ["kr/claude-sonnet-5", "kr/claude-haiku-4.5"]
assert set(llm.PROVEDORES) == {"publico", "kimi"}
assert llm.definir_provedor_e_modelo("kimi", "moonshotai/kimi-k3.1-pro")
assert llm.ROTAS["conversa"].modelo == "moonshotai/kimi-k3.1-pro"
assert llm.definir_provedor_e_modelo("publico", "kr/claude-sonnet-5")
assert llm.ROTAS["conversa"].modelo == "kr/claude-sonnet-5"
assert llm.definir_provedor_e_modelo("publico", "kr/claude-haiku-4.5")
assert llm.ROTAS["conversa"].modelo == "kr/claude-haiku-4.5"
print("Modelos OmniRoute conferidos")
'''
    import site
    env = {**os.environ, "PYTHONPATH": str(raiz), "TEST_PROFILE": str(tmp_path),
           "HOME": str(tmp_path / "casa"), "LOCALAPPDATA": str(tmp_path / "local"),
           "PYTHONUSERBASE": site.getuserbase()}
    resultado = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, env=env,
                               capture_output=True, text=True, timeout=30)
    assert resultado.returncode == 0, resultado.stderr[-2000:]
    assert "Modelos OmniRoute conferidos" in resultado.stdout


def test_formulario_das_configuracoes_carrega_testa_e_salva(tmp_path):
    from functools import partial
    from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from playwright.sync_api import sync_playwright
    raiz = Path(__file__).resolve().parents[1]
    class Assets(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), partial(Assets, directory=str(raiz / "web")))
    thread = Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    estado = {"disponivel": True, "nome": "Rafa", "provedor": "omniroute",
              "base": "http://127.0.0.1:20128/v1", "modelo": "kr/claude-sonnet-5",
              "modelos": ["kr/claude-sonnet-5"], "tem_chave": True,
              "voz": {"ativa": False}, "microfone": {"ativo": False}, "discord": {"ativo": False}}
    chamadas = []
    def ponte(nome, args):
        chamadas.append((nome, args))
        if nome == "provedor_publico_estado": return estado
        if nome == "provedor_publico_modelos":
            assert args[0]["modelos"] == ["kr/claude-sonnet-5"]
            assert args[0]["manter_chave"] is True
            return {"ok": True, "modelos": ["kr/claude-haiku-4.5", "kr/claude-sonnet-5"]}
        if nome == "provedor_publico_testar":
            assert args[0]["modelo"] == "kr/claude-haiku-4.5"
            return {"ok": True, "recibo": "recibo-teste"}
        if nome == "provedor_publico_salvar":
            assert args[1] == "recibo-teste"
            assert args[0]["modelos"] == ["kr/claude-haiku-4.5", "kr/claude-sonnet-5"]
            return {"ok": True, "mensagem": "Conexão salva. Reabra a Emily."}
        if nome in {"ptt_tecla_estado", "discord_modelo", "visual_modelo_estado", "estado_automacao",
                    "permissoes_estado", "gateway_endpoint_estado", "emily_atualizacao_inicio",
                    "memoria_unificada_estado", "casa_estado", "voz_fish_estado"}: return {}
        if nome in {"listar_memoria", "listar_pessoas_discord", "tv_dispositivos", "sugestoes"}: return []
        if nome == "volume_voz": return 1
        if nome == "sistema": return {"cpu": 0, "ram": 0}
        return {}
    capturas = raiz / "public-release/output/omniroute"
    capturas.mkdir(parents=True, exist_ok=True)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1180, "height": 850})
            erros = []
            page.on("pageerror", lambda e: erros.append(str(e)))
            page.expose_function("ponteTeste", ponte)
            page.add_init_script("""window.pywebview = {api: new Proxy({}, {get: (_, nome) => (...args) => window.ponteTeste(nome, args)})};""")
            page.goto(f"http://127.0.0.1:{servidor.server_port}/index.html")
            page.wait_for_function("!!window.Emily && !!document.querySelector('#btn-config')")
            page.locator('#btn-config').click()
            page.locator('[data-cfg-abrir="provedor"]').wait_for(state="visible")
            page.locator('[data-cfg-abrir="provedor"]').click()
            page.locator('#cfg-provedor-base').wait_for(state="visible")
            assert page.locator('#cfg-provedor-testar').is_disabled()
            page.locator('#cfg-provedor-modelos').click()
            page.wait_for_function("document.getElementById('cfg-provedor-modelo').options.length === 2")
            page.locator('#cfg-provedor-modelo').evaluate("el => { el.value = 'kr/claude-haiku-4.5'; el.dispatchEvent(new Event('change', {bubbles:true})); }")
            assert page.locator('#cfg-provedor-modelo option').count() == 2
            page.locator('#cfg-provedor-consentimento').check()
            assert page.locator('#cfg-provedor-testar').is_enabled()
            page.locator('#cfg-provedor-testar').click()
            page.wait_for_function("document.getElementById('cfg-provedor-status').textContent.includes('salva')")
            assert page.locator('#cfg-provedor-chave').input_value() == ""
            page.screenshot(path=str(capturas / "configuracoes-omniroute.png"), full_page=True, animations="disabled")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not erros, erros
            assert [c[0] for c in chamadas if c[0].startswith("provedor_publico")] == [
                "provedor_publico_estado", "provedor_publico_modelos", "provedor_publico_testar", "provedor_publico_salvar"]
            browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)


def test_pagina_de_provedor_fica_oculta_no_perfil_privado():
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread
    from playwright.sync_api import sync_playwright
    raiz = Path(__file__).resolve().parents[1]
    class Assets(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), partial(Assets, directory=str(raiz / "web")))
    thread = Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            def ponte(nome, args):
                if nome == "provedor_publico_estado": return {"disponivel": False}
                if nome in {"ptt_tecla_estado", "discord_modelo", "visual_modelo_estado", "estado_automacao",
                            "permissoes_estado", "gateway_endpoint_estado", "emily_atualizacao_inicio",
                            "memoria_unificada_estado", "casa_estado", "voz_fish_estado"}: return {}
                if nome in {"listar_memoria", "listar_pessoas_discord", "tv_dispositivos", "sugestoes"}: return []
                if nome == "volume_voz": return 1
                if nome == "sistema": return {"cpu": 0, "ram": 0}
                return {}
            page.expose_function("ponteTeste", ponte)
            page.add_init_script("""window.pywebview = {api: new Proxy({}, {get: (_, nome) => (...args) => window.ponteTeste(nome, args)})};""")
            page.goto(f"http://127.0.0.1:{servidor.server_port}/index.html")
            page.wait_for_function("!!window.Emily && !!document.querySelector('#btn-config')")
            page.locator('#btn-config').click()
            page.wait_for_function("document.querySelectorAll('#cfg-corpo .secao').length > 0")
            assert page.locator('[data-cfg-abrir="provedor"]').is_hidden()
            assert page.locator('#cfg-provedor').is_hidden()
            browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)
