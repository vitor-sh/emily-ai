"""Navegador interno real: quadros por transmissão, cursor, upload e download."""

import functools
import http.server
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PAGINA = """<!doctype html><html><body style="margin:0;font:16px sans-serif">
<a id="link" href="/x" style="position:absolute;left:10px;top:10px">um link qualquer</a>
<input id="campo" style="position:absolute;left:10px;top:60px;width:200px;height:30px">
<p style="position:absolute;left:10px;top:120px;margin:0">texto comum do paragrafo</p>
<input id="arquivo" type="file" style="position:absolute;left:10px;top:200px;width:250px;height:40px">
<a id="baixar" href="/dados.bin" download style="position:absolute;left:10px;top:300px">baixar</a>
<div style="position:absolute;left:400px;top:400px;width:30px;height:30px;background:red;animation:a .5s infinite alternate"></div>
<style>@keyframes a{to{transform:translateX(200px)}}</style>
</body></html>"""


@pytest.fixture
def navegador(tmp_path, monkeypatch):
    import navegador_interno
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Playwright indisponível: {exc}")
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text(PAGINA)
    (site / "dados.bin").write_bytes(b"x" * 300_000)

    class H(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(H, directory=str(site)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    home.mkdir()
    downloads = tmp_path / "Downloads"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(navegador_interno, "_pasta_downloads", lambda: downloads)
    monkeypatch.setattr(navegador_interno, "_encerrando", False)
    monkeypatch.setattr(navegador_interno, "_thread", None)
    monkeypatch.setattr(navegador_interno, "_usuario_ativo", False)
    yield navegador_interno, f"http://127.0.0.1:{srv.server_address[1]}/index.html", downloads
    navegador_interno.encerrar()
    srv.shutdown()


def _cmd(ni, *args):
    r = ni.comando(*args, origem="usuario", timeout=40)
    assert r.get("ok"), r
    return r


def test_fluxo_cursor_upload_e_download(navegador, tmp_path):
    ni, url, downloads = navegador
    _cmd(ni, "abrir", url)
    info = _cmd(ni, "info")
    assert info["token_fluxo"] == ni.TOKEN_FLUXO
    assert "imagem" not in info  # o painel não paga mais captura por consulta

    # Transmissão: vários quadros novos em ~1,5 s, sem pedir captura.
    seq, quadros, fim = 0, 0, time.monotonic() + 1.5
    while time.monotonic() < fim:
        q = ni.quadro_desde(seq, espera=1.0)
        if q:
            assert q["jpeg"][:2] == b"\xff\xd8"
            seq, quadros = q["seq"], quadros + 1
    assert quadros >= 10, quadros

    # Cursor real da página.
    assert _cmd(ni, "cursor", 20, 15)["cursor"] == "pointer"
    assert _cmd(ni, "mover", 50, 75)["cursor"] == "text"
    assert _cmd(ni, "cursor", 20, 128)["cursor"] == "text"
    assert _cmd(ni, "cursor", 600, 700)["cursor"] == "default"

    # Clique rápido para o usuário: sem a espera de 350 ms da Emily.
    inicio = time.monotonic()
    _cmd(ni, "clicar", 50, 75, "left")
    assert time.monotonic() - inicio < 0.35

    # Upload: o clique no input vira pedido pendente; o arquivo escolhido entra na página.
    r = _cmd(ni, "clicar", 60, 220, "left")
    assert r["upload_pendente"]["origem"] == "usuario"
    enviado = tmp_path / "foto.txt"
    enviado.write_text("oi")
    _cmd(ni, "enviar_arquivos", [str(enviado)], "")
    assert "upload_pendente" not in _cmd(ni, "info")
    nome = ni.comando("ler", origem="usuario")
    assert nome["ok"]
    _cmd(ni, "abrir", url)  # recarrega e confere pelo JS da própria página
    _cmd(ni, "clicar", 60, 220, "left")
    _cmd(ni, "enviar_arquivos", [str(enviado)], "")

    # Download com progresso e nome real na pasta de downloads.
    _cmd(ni, "clicar", 25, 308, "left")
    fim = time.monotonic() + 10
    item = None
    while time.monotonic() < fim:
        lista = _cmd(ni, "info")["downloads"]
        item = lista[-1] if lista else None
        if item and item["estado"] != "baixando":
            break
        time.sleep(0.2)
    assert item and item["estado"] == "concluido", item
    assert Path(item["caminho"]) == downloads / "dados.bin"
    assert (downloads / "dados.bin").stat().st_size == 300_000


def test_sem_pedido_de_arquivo_enviar_explica(navegador, tmp_path):
    ni, url, _ = navegador
    _cmd(ni, "abrir", url)
    arquivo = tmp_path / "a.txt"
    arquivo.write_text("x")
    r = ni.comando("enviar_arquivos", [str(arquivo)], "", origem="usuario", timeout=30)
    assert not r["ok"] and "não está pedindo arquivo" in r["erro"]
    _cmd(ni, "enviar_arquivos", [str(arquivo)], "#arquivo")
