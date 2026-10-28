"""Mede quanto custa UMA chamada JS -> Python pela ponte do pywebview (backend GTK, igual ao app).

Abre uma janela mínima, chama api.eco() 40 vezes em série e 20 em paralelo, imprime e fecha.
Uso: python3 tools/bench_ponte.py
"""
import json
import sys

import webview


class Api:
    def eco(self, x=0):
        return x

    def resultado(self, texto):
        with open(sys.argv[1] if len(sys.argv) > 1 else "build-bench-ponte.json", "w") as f:
            f.write(texto)
        # destroy() de dentro de uma chamada da ponte trava no GTK; fecha fora dela.
        import threading
        threading.Timer(0.2, webview.windows[0].destroy).start()


JS = r"""
(async () => {
  while (!window.pywebview?.api?.eco) await new Promise(r => setTimeout(r, 30));
  await pywebview.api.eco(0);
  const serie = [];
  for (let i = 0; i < 40; i++) { const a = performance.now(); await pywebview.api.eco(i); serie.push(performance.now() - a); }
  serie.sort((a, b) => a - b);
  const a = performance.now();
  await Promise.all([...Array(20)].map((_, i) => pywebview.api.eco(i)));
  const par = performance.now() - a;
  pywebview.api.resultado(JSON.stringify({ mediana_ms: +serie[20].toFixed(1), p90_ms: +serie[36].toFixed(1),
    max_ms: +serie[39].toFixed(1), vinte_em_paralelo_ms: +par.toFixed(1) }));
})();
"""

janela = webview.create_window("bench ponte", html="<p>medindo</p>", js_api=Api(), width=300, height=200)
janela.events.loaded += lambda: janela.run_js(JS)
webview.start(private_mode=True)
