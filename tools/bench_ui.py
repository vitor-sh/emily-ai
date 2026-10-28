"""Mede a fluidez da interface web da Emily no MESMO motor do app (WebKitGTK).

Serve web/ por HTTP local (modo oficina, api de mentira), abre numa janela 1180x780 e mede:
  - quadros por segundo e quadros longos (>25 ms) com a tela parada;
  - tempo de cada troca de tela (clique até o quadro seguinte ser desenhado);
  - FPS durante rolagem do chat.
Uso: python3 tools/bench_ui.py [--sem-efeitos]   (DRI_PRIME=1 para a placa dedicada)
--sem-efeitos injeta CSS que tira backdrop-filter/filter/animações infinitas, para comparar.
"""
import functools
import http.server
import json
import socketserver
import sys
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

import os  # noqa: E402
# EMILY_WEB=<pasta> mede outra cópia da interface (comparação antes/depois).
WEB = Path(os.environ.get("EMILY_WEB") or Path(__file__).resolve().parent.parent / "web")
SEM_EFEITOS = "--sem-efeitos" in sys.argv
# --ocioso N: só abre a tela inicial e fica N segundos parada (para medir CPU de fundo).
OCIOSO = int(sys.argv[sys.argv.index("--ocioso") + 1]) if "--ocioso" in sys.argv else 0

handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))
handler.log_message = lambda *a: None
srv = socketserver.TCPServer(("127.0.0.1", 0), handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
porta = srv.server_address[1]

MEDIR = r"""
(async () => {
  const esperar = ms => new Promise(r => setTimeout(r, ms));
  const quadro = () => new Promise(r => requestAnimationFrame(r));
  async function fps(ms) {
    const t = []; const fim = performance.now() + ms;
    while (performance.now() < fim) t.push(await new Promise(r => requestAnimationFrame(r)));
    const d = t.slice(1).map((v, i) => v - t[i]);
    d.sort((a, b) => a - b);
    return { fps: +(1000 * d.length / (t[t.length - 1] - t[0])).toFixed(1),
             p95_ms: +d[Math.floor(d.length * .95)].toFixed(1),
             longos: d.filter(x => x > 25).length };
  }
  const longTasks = [];
  try { new PerformanceObserver(l => l.getEntries().forEach(e => longTasks.push(e.duration)))
          .observe({ type: 'longtask', buffered: true }); } catch (_) {}
  await esperar(3500);
  const r = { ocioso_inicio: await fps(3000) };
  const telas = ['config', 'inicio', 'code', 'inicio', 'cloud', 'inicio', 'perfil', 'inicio'];
  r.trocas_ms = [];
  for (const t of telas) {
    const a = performance.now();
    irPara(t, { forcar: true });
    const js = performance.now() - a;          // parte síncrona (montar DOM)
    void document.body.offsetHeight;
    const layout = performance.now() - a - js; // estilo + layout forçados
    await quadro(); await quadro();
    r.trocas_ms.push([t, +(performance.now() - a).toFixed(0), 'js', +js.toFixed(0), 'layout', +layout.toFixed(0),
                      'nos', document.querySelectorAll('#palco *').length]);
    await esperar(400);
  }
  // Só a troca de classe do body (recalcula estilo do documento inteiro), sem montar tela.
  r.so_classe_body_ms = [];
  for (const c of ['modo-code', 'modo-cloud', 'modo-config']) {
    const a = performance.now();
    document.body.classList.add(c); void document.body.offsetHeight;
    const b = performance.now();
    document.body.classList.remove(c); void document.body.offsetHeight;
    r.so_classe_body_ms.push([c, +(b - a).toFixed(0), +(performance.now() - b).toFixed(0)]);
    await esperar(200);
  }
  r.nos_documento = document.querySelectorAll('*').length;
  // Qual folha de estilo pesa na troca para Code/Cloud/Config: desliga uma por vez e remede.
  const medirTroca = async t => {
    irPara('inicio', { forcar: true }); await quadro(); await quadro(); await esperar(250);
    const a = performance.now();
    irPara(t, { forcar: true }); void document.body.offsetHeight;
    const layout = performance.now() - a;
    await quadro(); await quadro();
    return [+layout.toFixed(0), +(performance.now() - a).toFixed(0)];
  };
  // Regime estável: cada troca 5 vezes, mediana de [layout síncrono, até o 2º quadro].
  const med = xs => xs.slice().sort((a, b) => a - b)[Math.floor(xs.length / 2)];
  r.estavel = {};
  for (const t of ['config', 'code', 'cloud', 'perfil', 'chat']) {
    const l = [], q = [];
    for (let i = 0; i < 5; i++) { const [a, b] = await medirTroca(t); l.push(a); q.push(b); }
    r.estavel[t] = [med(l), med(q)];
  }
  irPara('chat', { forcar: true }); await esperar(600);
  const lista = document.querySelector('#palco') || document.scrollingElement;
  const rolar = (async () => { for (let i = 0; i < 90; i++) { lista.scrollTop += (i % 30 < 15 ? 40 : -40); await quadro(); } })();
  r.rolagem_chat = await fps(1500); await rolar;
  irPara('inicio', { forcar: true }); await esperar(500);
  r.ocioso_fim = await fps(3000);
  r.longtasks = longTasks.length; r.longtask_max_ms = Math.round(Math.max(0, ...longTasks));
  return JSON.stringify(r);
})()
"""

CSS_SEM_EFEITOS = """
*, *::before, *::after { backdrop-filter: none !important; -webkit-backdrop-filter: none !important;
  filter: none !important; animation-iteration-count: 1 !important; }
"""

win = Gtk.Window(title="bench emily")
win.set_default_size(1180, 780)
cm = WebKit2.UserContentManager()
if SEM_EFEITOS:
    cm.add_style_sheet(WebKit2.UserStyleSheet(CSS_SEM_EFEITOS, WebKit2.UserContentInjectedFrames.ALL_FRAMES,
                                              WebKit2.UserStyleLevel.USER, None, None))
view = WebKit2.WebView.new_with_user_content_manager(cm)
win.add(view)
win.show_all()


def carregou(v, ev):
    if ev != WebKit2.LoadEvent.FINISHED:
        return
    if OCIOSO:
        GLib.timeout_add(OCIOSO * 1000, Gtk.main_quit)
        return

    def fim(obj, res):
        try:
            val = v.call_async_javascript_function_finish(res)
            print(json.dumps(json.loads(val.to_string()), indent=1))
        except Exception as e:  # noqa: BLE001
            print("ERRO:", e)
        Gtk.main_quit()
    # evaluate_javascript não espera Promise; a função assíncrona espera.
    v.call_async_javascript_function("return await " + MEDIR.strip(), -1, None, None, None, None, fim)


view.connect("load-changed", carregou)
view.load_uri(f"http://127.0.0.1:{porta}/index.html")
GLib.timeout_add(60000, Gtk.main_quit)
Gtk.main()
