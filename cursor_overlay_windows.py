"""Cursor animado da Emily no Windows: uma janela transparente que segue o agente visual.

É o mesmo desenho do cursor do navegador interno (web/cursor-emily.js): seta
escura de cantos arredondados, contorno branco e brilho na cor de destaque. A
janela fica por cima de tudo, deixa os cliques passarem e é excluída das
capturas de tela (WDA_EXCLUDEFROMCAPTURE), então o modelo nunca a vê.

O desenho anda até o ponto da próxima ação por uma curva com mola e pulsa ao
clicar. Roda numa thread própria com um laço de mensagens Win32; toda falha
aqui é silenciosa, porque o cursor é enfeite e não pode atrapalhar o agente.
"""
from __future__ import annotations

import math
import os
import queue
import threading
import time
from typing import Optional

TAMANHO = 64           # janela quadrada, em pixels físicos
PONTA = (22, 20)       # onde fica a ponta da seta dentro da janela
FPS = 60
TAMANHO_SETA = 1.35  # ~24 px de altura, como o cursor de referência
COR_PADRAO = (201, 100, 66)  # --acento da Emily (#c96442)
HABILITADO = os.getenv("EMILY_AGENTE_UI_CURSOR_ANIMADO", "1") != "0"


def _cor_padrao() -> tuple[int, int, int]:
    valor = os.getenv("EMILY_AGENTE_UI_CURSOR_COR", "").strip().lstrip("#")
    if len(valor) == 6:
        try:
            return tuple(int(valor[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
        except ValueError:
            pass
    return COR_PADRAO


# ── desenho ─────────────────────────────────────────────────────────

def _seta(escala: float, giro_graus: float) -> list[tuple[float, float]]:
    """Contorno da seta (ponta na origem), girado e ampliado, em coordenadas da janela.

    Seta larga de ponta para cima e à esquerda, com um entalhe na base: a mesma
    silhueta de web/cursor-emily.js.
    """
    base = [(0.0, 0.0), (16.5, 6.6), (10.5, 10.5), (6.6, 17.6)]
    escala *= TAMANHO_SETA
    rad = math.radians(giro_graus)
    cos, sen = math.cos(rad), math.sin(rad)
    return [(PONTA[0] + (x * cos - y * sen) * escala, PONTA[1] + (x * sen + y * cos) * escala)
            for x, y in base]


def _arredondar(pontos: list[tuple[float, float]], raio: float, passos: int = 6) -> list[tuple[float, float]]:
    """Troca cada canto do polígono por um arco curto (cantos arredondados)."""
    saida = []
    n = len(pontos)

    def ponto_em(a, b, d):
        dx, dy = b[0] - a[0], b[1] - a[1]
        comp = math.hypot(dx, dy) or 1.0
        d = min(d, comp / 2)
        return (a[0] + dx / comp * d, a[1] + dy / comp * d)

    for i in range(n):
        ant, atual, prox = pontos[i - 1], pontos[i], pontos[(i + 1) % n]
        p1, p2 = ponto_em(atual, ant, raio), ponto_em(atual, prox, raio)
        for k in range(passos + 1):
            t = k / passos
            saida.append(((1 - t) ** 2 * p1[0] + 2 * (1 - t) * t * atual[0] + t * t * p2[0],
                          (1 - t) ** 2 * p1[1] + 2 * (1 - t) * t * atual[1] + t * t * p2[1]))
    return saida


def desenhar_quadro(cor: tuple[int, int, int], escala: float = 1.0, giro: float = -8.0,
                    opacidade: float = 1.0, pulso: float = -1.0):
    """Imagem RGBA (PIL) de um quadro do cursor. pulso de 0 a 1 desenha o anel de clique."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    sobre = 4  # desenha em 4x e reduz: bordas lisas
    t = TAMANHO * sobre
    forma = [(x * sobre, y * sobre) for x, y in _arredondar(_seta(escala, giro), 1.3 * escala)]
    miolo = Image.new("L", (t, t), 0)
    ImageDraw.Draw(miolo).polygon(forma, fill=255)
    # Contorno branco: a própria forma engordada ~2 px.
    borda = miolo.filter(ImageFilter.MaxFilter(2 * int(2.1 * sobre * escala) + 1))
    borda = borda.filter(ImageFilter.GaussianBlur(sobre * 0.4))

    imagem = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    for raio, forca in ((15, 0.55), (6, 0.85)):
        halo = borda.filter(ImageFilter.GaussianBlur(raio * sobre / 2)).point(lambda a, f=forca: int(a * f))
        camada = Image.new("RGBA", (t, t), (*cor, 0))
        camada.putalpha(halo)
        imagem.alpha_composite(camada)
    sombra = Image.new("RGBA", (t, t), (0, 0, 0, 0))
    sombra.putalpha(ImageChops.offset(borda, 0, int(1.5 * sobre)).filter(
        ImageFilter.GaussianBlur(2 * sobre)).point(lambda a: int(a * 0.35)))
    imagem.alpha_composite(sombra)
    branco = Image.new("RGBA", (t, t), (255, 255, 255, 0))
    branco.putalpha(borda)
    imagem.alpha_composite(branco)
    preto = Image.new("RGBA", (t, t), (18, 18, 20, 0))
    preto.putalpha(miolo)
    imagem.alpha_composite(preto)
    if 0.0 <= pulso <= 1.0:
        raio = (6 + 18 * pulso) * sobre
        alfa = int(240 * (1 - pulso))
        cx, cy = PONTA[0] * sobre, PONTA[1] * sobre
        ImageDraw.Draw(imagem).ellipse((cx - raio, cy - raio, cx + raio, cy + raio),
                                       outline=(*cor, alfa), width=max(1, int(2 * sobre)))
    imagem = imagem.resize((TAMANHO, TAMANHO), Image.LANCZOS)
    if opacidade < 1.0:
        imagem.putalpha(imagem.getchannel("A").point(lambda a: int(a * max(0.0, opacidade))))
    return imagem


# ── movimento ───────────────────────────────────────────────────────

def caminho(inicio: tuple[float, float], fim: tuple[float, float]):
    """Pontos de controle da curva: sai reta, arqueia para o lado e chega mirando."""
    dx, dy = fim[0] - inicio[0], fim[1] - inicio[1]
    dist = math.hypot(dx, dy)
    if dist < 1:
        return None
    nx, ny = -dy / dist, dx / dist
    lado = 1 if (dx >= 0) == (dy >= 0) else -1
    arco = min(140.0, dist * 0.18) * lado
    p1 = (inicio[0] + dx * 0.3 + nx * arco, inicio[1] + dy * 0.3 + ny * arco)
    p2 = (fim[0] - dx * 0.12 + nx * arco * 0.25, fim[1] - dy * 0.12 - abs(arco) * 0.15)
    return inicio, p1, p2, fim, dist


def ponto_bezier(c, t: float) -> tuple[float, float]:
    p0, p1, p2, p3 = c[:4]
    u = 1 - t
    return (u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
            u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1])


def suavizar(t: float) -> float:
    """Acelera e freia como uma mola bem amortecida (sem passar do ponto)."""
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3 * (1 + 3 * t)


def duracao_viagem(dist: float) -> float:
    return min(0.55, 0.18 + dist / 2600)


# ── janela Win32 ────────────────────────────────────────────────────

_APIS = None


def _apis():
    """user32 e gdi32 com tipos declarados: em 64 bits os handles não cabem em int."""
    global _APIS
    if _APIS is not None:
        return _APIS
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    user32.GetDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.HDC,
        ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _APIS = (user32, gdi32)
    return _APIS

class CursorOverlayWindows:
    """Janela em camadas que desenha o cursor da Emily. Métodos são seguros entre threads."""

    def __init__(self, cor: Optional[tuple[int, int, int]] = None) -> None:
        self.cor = cor or _cor_padrao()
        self._fila: "queue.Queue[tuple]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._pronto = threading.Event()
        self._hwnd = 0
        self._ativo = False

    @staticmethod
    def disponivel() -> bool:
        return os.name == "nt" and HABILITADO

    def mostrar(self) -> None:
        if not self.disponivel():
            return
        if self._thread is None or not self._thread.is_alive():
            self._pronto.clear()
            self._thread = threading.Thread(target=self._laco, name="emily-cursor-overlay", daemon=True)
            self._thread.start()
            self._pronto.wait(2.0)
        self._fila.put(("mostrar",))

    def ir(self, x: int, y: int, clicar: bool = False) -> float:
        """Anima até (x, y) em pixels de tela. Devolve quanto tempo a viagem leva."""
        if not self._ativo:
            return 0.0
        self._fila.put(("ir", float(x), float(y), bool(clicar)))
        return 0.0

    def clicar(self) -> None:
        if self._ativo:
            self._fila.put(("clicar",))

    def esconder(self) -> None:
        if self._ativo:
            self._fila.put(("esconder",))

    def encerrar(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            self._fila.put(("sair",))
            self._thread.join(1.5)
        self._thread = None
        self._ativo = False

    # A partir daqui, só a thread do overlay.

    def _laco(self) -> None:
        try:
            self._criar_janela()
        except Exception as exc:  # noqa: BLE001
            print(f"[CURSOR_EMILY] overlay indisponível: {exc}")
            self._pronto.set()
            return
        self._ativo = True
        self._pronto.set()
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        msg = wintypes.MSG()
        pos = None              # posição atual da ponta, em tela
        viagem = None           # (curva, inicio, duracao, clicar)
        pulso_inicio = -1.0
        visivel = 0.0
        alvo_visivel = 0.0
        ultimo_desenho = None
        intervalo = 1.0 / FPS
        while True:
            while user32.PeekMessageW(ctypes.byref(msg), 0, 0, 0, 1):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            agora = time.monotonic()
            try:
                while True:
                    cmd = self._fila.get_nowait()
                    if cmd[0] == "sair":
                        user32.DestroyWindow(self._hwnd)
                        self._ativo = False
                        return
                    if cmd[0] == "mostrar":
                        alvo_visivel = 1.0
                    elif cmd[0] == "esconder":
                        alvo_visivel = 0.0
                    elif cmd[0] == "clicar":
                        pulso_inicio = agora
                    elif cmd[0] == "ir":
                        fim = (cmd[1], cmd[2])
                        alvo_visivel = 1.0
                        if pos is None:
                            pos = fim
                            if cmd[3]:
                                pulso_inicio = agora
                        else:
                            c = caminho(pos, fim)
                            viagem = (c, agora, duracao_viagem(c[4]), cmd[3]) if c else None
                            if c is None and cmd[3]:
                                pulso_inicio = agora
            except queue.Empty:
                pass

            giro, escala = -8.0, 1.0
            if viagem is not None:
                c, inicio, duracao, clicar = viagem
                bruto = (agora - inicio) / max(0.01, duracao)
                t = suavizar(bruto)
                novo = ponto_bezier(c, t)
                if pos is not None:
                    vx, vy = novo[0] - pos[0], novo[1] - pos[1]
                    veloc = math.hypot(vx, vy)
                    if veloc > 0.4 and bruto < 0.92:
                        angulo = math.degrees(math.atan2(vy, vx))
                        giro = -8.0 + max(-28.0, min(28.0, (angulo - 60.0) * 0.18))
                        escala = 1.0 - min(0.12, veloc / 120.0)
                pos = novo
                if bruto >= 1.0:
                    pos = c[3]
                    viagem = None
                    if clicar:
                        pulso_inicio = agora
            # A visibilidade entra e sai suave.
            visivel += (alvo_visivel - visivel) * 0.25
            if abs(alvo_visivel - visivel) < 0.02:
                visivel = alvo_visivel
            pulso = (agora - pulso_inicio) / 0.46 if pulso_inicio >= 0 else -1.0
            if pulso > 1.0:
                pulso, pulso_inicio = -1.0, -1.0
            if pulso >= 0:
                escala *= 0.82 + 0.18 * min(1.0, pulso * 3)
            if pos is not None:
                chave = (round(pos[0]), round(pos[1]), round(giro, 1), round(escala, 2),
                         round(visivel, 2), round(pulso, 2))
                if chave != ultimo_desenho:
                    ultimo_desenho = chave
                    try:
                        self._pintar(pos, desenhar_quadro(self.cor, escala, giro, visivel, pulso))
                    except Exception as exc:  # noqa: BLE001
                        print(f"[CURSOR_EMILY] falha ao desenhar: {exc}")
            ocioso = viagem is None and pulso < 0 and visivel == alvo_visivel
            time.sleep(intervalo * (4 if ocioso else 1))

    def _criar_janela(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        WS_POPUP = 0x80000000
        WS_EX = 0x00080000 | 0x00000020 | 0x00000008 | 0x00000080 | 0x08000000
        # layered | transparent | topmost | toolwindow | noactivate
        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)
        user32.DefWindowProcW.restype = ctypes.c_ssize_t
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        self._wndproc = WNDPROC(lambda h, m, w, l: user32.DefWindowProcW(h, m, w, l))

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                        ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE),
                        ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        instancia = kernel32.GetModuleHandleW(None)
        classe = WNDCLASSW()
        classe.lpfnWndProc = self._wndproc
        classe.hInstance = instancia
        classe.lpszClassName = "EmilyCursorOverlay"
        user32.RegisterClassW(ctypes.byref(classe))  # falha se já existe: tudo bem
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                           wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        hwnd = user32.CreateWindowExW(WS_EX, "EmilyCursorOverlay", "Emily cursor", WS_POPUP,
                                      -TAMANHO * 2, -TAMANHO * 2, TAMANHO, TAMANHO, None, None, instancia, None)
        if not hwnd:
            raise OSError("CreateWindowExW falhou")
        # Fora das capturas: o modelo não pode ver o próprio cursor (Windows 10 2004+).
        user32.SetWindowDisplayAffinity(hwnd, 0x00000011)
        user32.ShowWindow(hwnd, 8)  # SW_SHOWNA: aparece sem roubar o foco
        self._hwnd = hwnd

    def _pintar(self, pos: tuple[float, float], imagem) -> None:
        """UpdateLayeredWindow com alfa por pixel."""
        import ctypes
        from ctypes import wintypes

        user32, gdi32 = _apis()
        largura, altura = imagem.size
        # BGRA pré-multiplicado, de cima para baixo.
        r, g, b, a = imagem.split()
        from PIL import Image, ImageChops
        r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))
        dados = Image.merge("RGBA", (b, g, r, a)).tobytes()

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                        ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                        ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]

        cabecalho = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), largura, -altura, 1, 32, 0, 0, 0, 0, 0, 0)
        tela = user32.GetDC(None)
        memoria = gdi32.CreateCompatibleDC(tela)
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(tela, ctypes.byref(cabecalho), 0, ctypes.byref(bits), None, 0)
        try:
            ctypes.memmove(bits, dados, len(dados))
            antigo = gdi32.SelectObject(memoria, bitmap)
            destino = wintypes.POINT(int(round(pos[0])) - PONTA[0], int(round(pos[1])) - PONTA[1])
            tamanho = wintypes.SIZE(largura, altura)
            origem = wintypes.POINT(0, 0)
            mistura = BLENDFUNCTION(0, 0, 255, 1)
            user32.UpdateLayeredWindow(self._hwnd, tela, ctypes.byref(destino), ctypes.byref(tamanho),
                                       memoria, ctypes.byref(origem), 0, ctypes.byref(mistura), 2)
            # Mantém por cima mesmo quando outra janela "sempre visível" aparece.
            user32.SetWindowPos(self._hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0200)
            gdi32.SelectObject(memoria, antigo)
        finally:
            gdi32.DeleteObject(bitmap)
            gdi32.DeleteDC(memoria)
            user32.ReleaseDC(None, tela)
