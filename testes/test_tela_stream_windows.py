import io

from PIL import Image

import tela_stream as ts


class _Bruto:
    def __init__(self, w, h):
        self.size = (w, h)
        self.bgra = bytes([10, 20, 30, 255]) * (w * h)


class _SctFalso:
    monitors = [{"left": -100, "top": 0, "width": 300, "height": 50},
                {"left": 0, "top": 0, "width": 200, "height": 50},
                {"left": -100, "top": 0, "width": 100, "height": 50}]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def grab(self, area):
        return _Bruto(area["width"], area["height"])


def test_windows_captura_com_mss_sem_spectacle(monkeypatch):
    monkeypatch.setattr(ts.os, "name", "nt")
    monkeypatch.setattr(ts.mss, "mss", lambda: _SctFalso())

    def _proibido(*a, **k):
        raise AssertionError("não pode chamar processo externo no Windows")
    monkeypatch.setattr(ts.subprocess, "run", _proibido)
    img = ts._capturar_uma_vez()
    assert img.size == (300, 50)
    assert img.getpixel((5, 5)) == (30, 20, 10)


def test_recorte_de_monitor_com_left_negativo(monkeypatch):
    quadro = Image.new("RGB", (300, 50), (0, 0, 0))
    quadro.paste((255, 0, 0), (0, 0, 100, 50))      # monitor da esquerda
    quadro.paste((0, 0, 255), (100, 0, 300, 50))    # principal
    monkeypatch.setattr(ts, "_geometria", lambda: (
        _SctFalso.monitors[0], _SctFalso.monitors[1:]))
    monkeypatch.setattr(ts, "_capturar_uma_vez", lambda: quadro)
    ts._ULTIMA.update(img=None, w=0, h=0, ts=0.0)
    dados, _ = ts.capturar_jpeg(monitor=2, largura=900, unico=True)
    rec = Image.open(io.BytesIO(dados)).convert("RGB")
    assert rec.size == (100, 50)
    r, g, b = rec.getpixel((50, 25))
    assert r > 200 and b < 60
    ts._ULTIMA.update(img=None, w=0, h=0, ts=0.0)
    dados, _ = ts.capturar_jpeg(monitor=1, largura=900, unico=True)
    rec = Image.open(io.BytesIO(dados)).convert("RGB")
    assert rec.size == (200, 50)
    r, g, b = rec.getpixel((100, 25))
    assert b > 200 and r < 60
