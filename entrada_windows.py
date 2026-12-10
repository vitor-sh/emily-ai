"""Mouse e teclado do agente visual no Windows, separados do mouse do Vitor.

Como o agente do ChatGPT Desktop faz (ver relatório 01):
- O mouse do Vitor não acompanha a Emily. Ela não arrasta o cursor pela tela:
  cada clique é um "pulo" instantâneo até o ponto, o clique, e a volta do
  cursor para onde ele estava, tudo num único SendInput. Quem anda pela tela é
  o cursor animado dela (cursor_overlay_windows), que é outra janela.
- Um gancho de baixo nível (WH_MOUSE_LL / WH_KEYBOARD_LL) separa o que é físico
  do que é injetado (flag LLMHF_INJECTED). Se o Vitor mexer no mouse ou no
  teclado, a próxima ação da Emily espera ele parar e o agente olha a tela de
  novo antes de continuar. Esc físico cancela a tarefa.
"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from ctypes import wintypes
from typing import Callable, Optional

QUIETO_SEGUNDOS = 0.8   # tempo sem mexer no mouse antes de a Emily voltar a agir
ESPERA_MAXIMA = 20.0    # se o Vitor não larga o mouse, a ação é recusada

_INPUT_MOUSE, _INPUT_KEYBOARD = 0, 1
_MOVE, _ABSOLUTO, _VIRTUAL = 0x0001, 0x8000, 0x4000
_BOTOES = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}
_RODA = 0x0800
_LLMHF_INJECTED, _LLKHF_INJECTED = 0x01, 0x10
_VK_ESCAPE = 0x1B


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    u.SendInput.restype = wintypes.UINT
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetSystemMetrics.argtypes = [ctypes.c_int]
    u.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    u.CallNextHookEx.restype = ctypes.c_ssize_t
    u.SetWindowsHookExW.restype = wintypes.HHOOK
    return u


def _absoluto(x: int, y: int) -> tuple[int, int]:
    """Coordenadas da área de trabalho virtual (todos os monitores) para 0..65535."""
    u = _user32()
    esquerda, topo = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
    largura, altura = max(1, u.GetSystemMetrics(78) - 1), max(1, u.GetSystemMetrics(79) - 1)
    return (round((int(x) - esquerda) * 65535 / largura), round((int(y) - topo) * 65535 / altura))


def _mouse(dx: int, dy: int, flags: int, dados: int = 0) -> _INPUT:
    entrada = _INPUT(type=_INPUT_MOUSE)
    entrada.u.mi = _MOUSEINPUT(dx, dy, dados, flags, 0, 0)
    return entrada


def posicao_cursor() -> tuple[int, int]:
    p = wintypes.POINT()
    _user32().GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _enviar(entradas: list[_INPUT]) -> None:
    vetor = (_INPUT * len(entradas))(*entradas)
    enviados = _user32().SendInput(len(entradas), vetor, ctypes.sizeof(_INPUT))
    if enviados != len(entradas):
        raise OSError(f"SendInput enviou {enviados} de {len(entradas)} eventos "
                      f"(erro {ctypes.get_last_error()})")


def clicar_e_voltar(x: int, y: int, botao: str = "left", cliques: int = 1) -> None:
    """Clica em (x, y) e devolve o cursor para onde o Vitor deixou, num lote só."""
    desce, sobe = _BOTOES.get(botao, _BOTOES["left"])
    origem = posicao_cursor()
    ax, ay = _absoluto(x, y)
    ox, oy = _absoluto(*origem)
    movimento = _MOVE | _ABSOLUTO | _VIRTUAL
    lote = [_mouse(ax, ay, movimento)]
    for _ in range(max(1, int(cliques))):
        lote += [_mouse(ax, ay, desce | movimento), _mouse(ax, ay, sobe | movimento)]
    lote.append(_mouse(ox, oy, movimento))
    _enviar(lote)


def rolar_e_voltar(x: int, y: int, quantidade: int) -> None:
    """Rola a roda do mouse com o ponteiro sobre (x, y) e devolve o cursor."""
    origem = posicao_cursor()
    ax, ay = _absoluto(x, y)
    ox, oy = _absoluto(*origem)
    movimento = _MOVE | _ABSOLUTO | _VIRTUAL
    _enviar([_mouse(ax, ay, movimento), _mouse(ax, ay, _RODA | movimento, ctypes.c_uint32(int(quantidade) * 120).value),
             _mouse(ox, oy, movimento)])


class VigiaEntrada:
    """Ganchos de baixo nível: separa o mouse e o teclado do Vitor dos eventos da Emily."""

    def __init__(self, ao_esc: Optional[Callable[[], None]] = None) -> None:
        self.ao_esc = ao_esc
        self._ultimo_fisico = 0.0
        self._fisicos = 0
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._pronto = threading.Event()
        self.ativo = False

    def iniciar(self) -> bool:
        if os.name != "nt":
            return False
        if self._thread is not None and self._thread.is_alive():
            return self.ativo
        self._pronto.clear()
        self._thread = threading.Thread(target=self._laco, name="emily-vigia-entrada", daemon=True)
        self._thread.start()
        self._pronto.wait(2.0)
        return self.ativo

    def parar(self) -> None:
        if self._thread is not None and self._thread.is_alive() and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
            self._thread.join(1.5)
        self._thread = None
        self.ativo = False

    def contagem(self) -> int:
        """Quantos eventos físicos houve desde que o vigia começou (só cresce)."""
        return self._fisicos

    def segundos_desde_fisico(self) -> float:
        if not self._ultimo_fisico:
            return float("inf")
        return time.monotonic() - self._ultimo_fisico

    def esperar_vitor_largar(self, cancelar: Optional[threading.Event] = None,
                             quieto: float = QUIETO_SEGUNDOS, maximo: float = ESPERA_MAXIMA) -> bool:
        """Espera o Vitor ficar `quieto` segundos sem mexer. False se passou do máximo."""
        if not self.ativo:
            return True
        limite = time.monotonic() + maximo
        while self.segundos_desde_fisico() < quieto:
            if time.monotonic() > limite:
                return False
            if cancelar is not None and cancelar.wait(0.05):
                return False
            if cancelar is None:
                time.sleep(0.05)
        return True

    def _marcar(self) -> None:
        self._ultimo_fisico = time.monotonic()
        self._fisicos += 1

    def _laco(self) -> None:
        u = _user32()
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        def mouse(codigo, wparam, lparam):
            if codigo >= 0:
                dados = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                if not dados.flags & _LLMHF_INJECTED:
                    self._marcar()
            return u.CallNextHookEx(None, codigo, wparam, lparam)

        def teclado(codigo, wparam, lparam):
            if codigo >= 0:
                dados = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if not dados.flags & _LLKHF_INJECTED:
                    self._marcar()
                    if dados.vkCode == _VK_ESCAPE and wparam in (0x0100, 0x0104) and self.ao_esc:
                        threading.Thread(target=self.ao_esc, daemon=True).start()
            return u.CallNextHookEx(None, codigo, wparam, lparam)

        self._proc_mouse, self._proc_teclado = PROC(mouse), PROC(teclado)
        u.SetWindowsHookExW.argtypes = [ctypes.c_int, PROC, wintypes.HINSTANCE, wintypes.DWORD]
        # Ganchos *_LL rodam nesta thread e aceitam hMod nulo; o GetModuleHandle
        # do ctypes devolve um handle truncado em 64 bits (erro 126).
        gancho_mouse = u.SetWindowsHookExW(14, self._proc_mouse, None, 0)   # WH_MOUSE_LL
        gancho_teclado = u.SetWindowsHookExW(13, self._proc_teclado, None, 0)  # WH_KEYBOARD_LL
        self.ativo = bool(gancho_mouse and gancho_teclado)
        self._pronto.set()
        if not self.ativo:
            print(f"[ENTRADA] não consegui instalar os ganchos de entrada (erro {ctypes.get_last_error()})")
        msg = wintypes.MSG()
        try:
            while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                u.TranslateMessage(ctypes.byref(msg))
                u.DispatchMessageW(ctypes.byref(msg))
        finally:
            for gancho in (gancho_mouse, gancho_teclado):
                if gancho:
                    u.UnhookWindowsHookEx(gancho)
            self.ativo = False
