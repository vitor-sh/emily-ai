"""Captura por título/aplicativo sem trocar a janela em primeiro plano."""
from __future__ import annotations

import base64
import ctypes
import io
import os
import threading

_capturando = threading.Lock()


def _imagem_da_janela(hwnd):
    import win32gui
    import win32ui
    from PIL import Image

    esquerda, cima, direita, baixo = win32gui.GetWindowRect(hwnd)
    largura, altura = direita - esquerda, baixo - cima
    if largura <= 0 or altura <= 0 or largura * altura > 32_000_000:
        raise ValueError("A janela não tem dimensões utilizáveis para captura.")
    hdc = win32gui.GetWindowDC(hwnd)
    if not hdc:
        raise OSError("O Windows não liberou a captura da janela.")
    copia = bitmap = None
    try:
        origem = win32ui.CreateDCFromHandle(hdc)
        copia = origem.CreateCompatibleDC()
        bitmap = win32ui.CreateBitmap()
        bitmap.CreateCompatibleBitmap(origem, largura, altura)
        copia.SelectObject(bitmap)
        # PW_RENDERFULLCONTENT inclui superfícies compostas que implementam captura.
        if not ctypes.windll.user32.PrintWindow(ctypes.c_void_p(hwnd),
                                               ctypes.c_void_p(copia.GetSafeHdc()), 2):
            raise OSError("O aplicativo não entregou uma imagem da janela em segundo plano.")
        info = bitmap.GetInfo()
        formatos = {24: "BGR", 32: "BGRX"}
        formato = formatos.get(info["bmBitsPixel"])
        if formato is None:
            raise OSError("A janela usa um formato de imagem incompatível com a captura.")
        return Image.frombytes("RGB", (largura, altura), bitmap.GetBitmapBits(True),
                               "raw", formato, info["bmWidthBytes"], 1)
    finally:
        if copia is not None:
            copia.DeleteDC()
        if bitmap is not None and bitmap.GetHandle():
            win32gui.DeleteObject(bitmap.GetHandle())
        win32gui.ReleaseDC(hwnd, hdc)


def _escolher(alvo: str, janelas: list[tuple[int, int, str, str]]) -> tuple[int, int, str, str]:
    termo = alvo.strip().casefold()
    exatas = [j for j in janelas if termo in (j[2].casefold(), j[3].casefold(),
                                               j[3].casefold().removesuffix(".exe"))]
    candidatas = exatas or [j for j in janelas if termo in j[2].casefold()]
    if not candidatas:
        raise ValueError(f"Não encontrei uma janela aberta para '{alvo}'.")
    if len(candidatas) > 1:
        titulos = " | ".join(j[2] for j in candidatas[:8])
        raise ValueError(f"Mais de uma janela corresponde a '{alvo}'. Escolha pelo título: {titulos}")
    return candidatas[0]


def capturar(alvo: str) -> tuple[str, str]:
    if not alvo.strip():
        raise ValueError("Indique o título da janela ou o nome do aplicativo.")
    if os.name != "nt":
        raise ValueError("A captura de janelas individuais está disponível no Windows.")

    import psutil
    import win32gui
    import win32process

    janelas = []

    def adicionar(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and (titulo := win32gui.GetWindowText(hwnd)):
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            try:
                executavel = psutil.Process(pid).name()
            except psutil.Error:
                executavel = ""
            janelas.append((hwnd, pid, titulo, executavel))
        return True

    win32gui.EnumWindows(adicionar, None)
    hwnd, pid, titulo, _ = _escolher(alvo, janelas)
    if not _capturando.acquire(blocking=False):
        raise ValueError("Uma captura de janela ainda está em andamento.")
    resultado = []
    terminou = threading.Event()

    def tirar_foto():
        try:
            if (not win32gui.IsWindow(hwnd) or win32gui.GetWindowText(hwnd) != titulo
                    or win32process.GetWindowThreadProcessId(hwnd)[1] != pid):
                raise ValueError("A janela mudou ou fechou antes da captura.")
            if win32gui.IsIconic(hwnd):
                raise ValueError(f"Restaure a janela '{titulo}' para eu conseguir capturá-la.")
            afinidade = ctypes.c_uint()
            if ctypes.windll.user32.GetWindowDisplayAffinity(ctypes.c_void_p(hwnd), ctypes.byref(afinidade)) and afinidade.value:
                raise ValueError(f"O aplicativo protege a janela '{titulo}' contra captura.")
            with _imagem_da_janela(hwnd) as imagem:
                imagem.thumbnail((1600, 1200))
                if all(minimo == maximo for minimo, maximo in imagem.getextrema()):
                    raise ValueError(f"O Windows devolveu uma imagem sem detalhes para '{titulo}'.")
                with io.BytesIO() as buffer:
                    imagem.save(buffer, format="JPEG", quality=85)
                    resultado.append(base64.b64encode(buffer.getvalue()).decode("ascii"))
        except Exception as erro:
            resultado.append(erro)
        finally:
            _capturando.release()
            terminou.set()

    try:
        threading.Thread(target=tirar_foto, daemon=True, name="emily-captura-janela").start()
    except RuntimeError:
        _capturando.release()
        raise
    if not terminou.wait(timeout=6):
        raise ValueError(f"A janela '{titulo}' demorou demais para responder à captura.")
    if isinstance(resultado[0], Exception):
        raise resultado[0]
    return resultado[0], titulo
