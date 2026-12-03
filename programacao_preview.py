"""Prévia visual da cópia web, sem ponte para a Emily instalada."""
import argparse
import functools
import http.server
import json
import os
from pathlib import Path
import threading
import time
from urllib.parse import unquote, urlsplit

from programacao_ambiente import navegador_chromium, origem_previa


def capture(url, output, width=1200, height=850, screen='', *, trace=None, seletor=''):
    origin = origem_previa(url)
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        executable = navegador_chromium(p.chromium.executable_path)
        browser = p.chromium.launch(headless=True, **({'executable_path':executable} if executable else {}))
        try:
            page = browser.new_page(viewport={'width':width, 'height':height}, service_workers='block')
            page.context.route('**/*', lambda route: route.continue_() if urlsplit(route.request.url)[:2]==origin[:2] else route.abort())
            if hasattr(page.context, 'route_web_socket'):
                page.context.route_web_socket('**/*', lambda ws: ws.close())
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            if trace:
                page.context.tracing.start(screenshots=True, snapshots=True, sources=False)
            result = {'erros_javascript': errors, 'largura': width, 'altura': height}
            try:
                page.goto(url, wait_until='networkidle', timeout=15000)
                page.wait_for_function('window.pywebview && window.pywebview.api', timeout=8000)
                if screen:
                    page.evaluate('(screen) => { if (typeof irPara !== "function") throw new Error("Navegação indisponível"); irPara(screen); }', screen)
                if seletor:
                    page.locator(seletor).first.wait_for(state='visible', timeout=3000)
                if output:
                    page.wait_for_timeout(300)
                    page.screenshot(path=str(output), full_page=True)
                    result['arquivo'] = str(output)
                if trace:
                    result['ok'] = not errors
                    if errors:
                        result['primeira_falha'] = errors[0][:360]
            except Exception as exc:
                if not trace:
                    raise
                result.update(ok=False, primeira_falha=str(exc).splitlines()[0][:360] or type(exc).__name__)
            finally:
                if trace:
                    if result.get('ok') is False:
                        try:
                            page.context.tracing.stop(path=str(trace))
                            result['trace'] = str(trace)
                        except Exception as exc:
                            result['erro_trace'] = type(exc).__name__
                    else:
                        page.context.tracing.stop()
            return result
        finally:
            browser.close()


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        self.server.ultimo_uso = time.monotonic()
        relative = unquote(urlsplit(self.path).path).lstrip('/') or 'index.html'
        rel = Path(relative)
        root = Path(self.directory)
        if rel.is_absolute() or any(part.startswith('.') for part in rel.parts):
            return self.send_error(403)
        path = root / rel  # apenas recursos públicos
        if not path.is_file():
            path = root / 'web' / rel
        allowed = {'web','img','assets','static'}
        if (not path.is_file() or not path.resolve().is_relative_to(root.resolve()) or
            path.relative_to(root).parts[0] not in allowed or path.is_symlink() or
            any(parent.is_symlink() for parent in path.parents if parent.is_relative_to(root))):
            return self.send_error(404)
        self.path = '/' + path.relative_to(root).as_posix()
        return super().do_GET()
    do_HEAD = do_GET
    def list_directory(self, path):
        self.send_error(403)
    def log_message(self, *args):
        pass


OCIOSO_MAX = float(os.environ.get('EMILY_PREVIEW_OCIOSO_S', '1200'))


def serve(workspace, ocioso=None):
    """Serve a prévia e encerra sozinha depois de ``ocioso`` segundos sem uso.

    Sem isso cada sessão deixava um servidor vivo para sempre e eles
    acumulavam (9 processos esquecidos no Windows).
    """
    if not (workspace/'web/index.html').is_file():
        raise ValueError('Esta sessão não contém web/index.html. Use executar para iniciar o servidor do projeto.')
    ocioso = OCIOSO_MAX if ocioso is None else float(ocioso)
    server = http.server.ThreadingHTTPServer(('127.0.0.1',0), functools.partial(Handler,directory=str(workspace)))
    server.ultimo_uso = time.monotonic()
    print(json.dumps({'url':f'http://127.0.0.1:{server.server_port}/',
        'tipo':'visual_com_dados_de_amostra','ponte_real':False}),flush=True)

    def vigiar():
        passo = min(30.0, max(0.05, ocioso/4))
        while True:
            time.sleep(passo)
            if time.monotonic() - server.ultimo_uso > ocioso:
                server.shutdown()
                return
    threading.Thread(target=vigiar, name='previa-ociosa', daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()


if __name__ == '__main__':
    args=argparse.ArgumentParser();args.add_argument('workspace');options=args.parse_args()
    serve(Path(options.workspace).resolve())
