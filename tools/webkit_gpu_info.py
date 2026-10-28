"""Mostra como o WebKitGTK desta máquina está desenhando (aceleração, renderer, DMA-BUF).

Abre webkit://gpu numa janela invisível, imprime o texto e sai.
Uso: python3 tools/webkit_gpu_info.py
"""
import gi

gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import GLib, Gtk, WebKit2  # noqa: E402

win = Gtk.Window(title="webkit gpu")
win.set_default_size(400, 300)
view = WebKit2.WebView()
win.add(view)
win.show_all()


def pronto(v, ev):
    if ev != WebKit2.LoadEvent.FINISHED:
        return

    def ler():
        def fim(obj, res):
            try:
                print(v.evaluate_javascript_finish(res).to_string())
            finally:
                Gtk.main_quit()
        v.evaluate_javascript("document.body.innerText", -1, None, None, None, fim)
        return False
    GLib.timeout_add(800, ler)


view.connect("load-changed", pronto)
view.load_uri("webkit://gpu")
GLib.timeout_add(15000, Gtk.main_quit)
Gtk.main()
