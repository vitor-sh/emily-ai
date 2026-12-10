"""Apps e janelas do Windows para o agente visual: achar, abrir e trazer para a frente.

A ideia vem do agente visual do ChatGPT Desktop. Ele lê os apps instalados do
mesmo lugar que o menu Iniciar (shell:AppsFolder), abre pelo identificador
canônico de cada um e, antes de olhar ou mexer, traz a janela certa para a
frente. Aqui o nome que o modelo escreve ("steam", "bloco de notas") vira um
app do catálogo; se o nome for ambíguo, o agente recebe a lista em vez de um
chute. Nada de "cmd /c start <nome>": era isso que abria o diálogo "O Windows
não pode encontrar steam".
"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

CACHE_SEGUNDOS = 300
TEMPO_ABRIR = 20.0  # apps como Steam e Discord demoram para mostrar a janela


def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or "").casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto).strip()


@dataclass
class App:
    nome: str
    id: str  # caminho de parsing do shell:AppsFolder (AUMID ou caminho do exe)
    exe: str = ""  # nome do executável, quando dá para saber, em minúsculas

    def como_dict(self) -> dict:
        return {"nome": self.nome, "id": self.id}


@dataclass
class Janela:
    hwnd: int
    titulo: str
    pid: int
    processo: str  # nome do executável em minúsculas
    minimizada: bool = False
    area: int = 0

    def como_dict(self) -> dict:
        return {"id": self.hwnd, "titulo": self.titulo, "processo": self.processo}


# Nomes que o modelo costuma usar e o nome do app no menu Iniciar.
APELIDOS = {
    "arquivos": "explorador de arquivos", "explorer": "explorador de arquivos",
    "file explorer": "explorador de arquivos", "explorador": "explorador de arquivos",
    "notepad": "bloco de notas", "calculator": "calculadora", "calc": "calculadora",
    "vscode": "visual studio code", "vs code": "visual studio code", "code": "visual studio code",
    "configuracoes": "configuracoes", "settings": "configuracoes",
    "paint": "paint", "cmd": "prompt de comando", "terminal": "terminal",
}

# Nomes de processo conhecidos, para achar a janela de um app já aberto.
PROCESSOS = {
    "steam": ("steamwebhelper.exe", "steam.exe"),
    "discord": ("discord.exe",),
    "brave": ("brave.exe",),
    "visual studio code": ("code.exe",),
    "explorador de arquivos": ("explorer.exe",),
    "bloco de notas": ("notepad.exe",),
    "calculadora": ("calculatorapp.exe", "applicationframehost.exe"),
    "spotify": ("spotify.exe",),
}

# O agente visual não abre nem mexe nestes (ver relatório 01: o ChatGPT nega
# terminais, caixa Executar e gerenciadores de senha no próprio binário).
BLOQUEADOS = ("prompt de comando", "powershell", "terminal", "windows terminal", "executar",
              "1password", "bitwarden", "keepass", "lastpass", "dashlane")

_cache: dict = {"quando": 0.0, "apps": []}
_trava = threading.Lock()


# ── catálogo de apps ────────────────────────────────────────────────

def _ler_apps_folder() -> list[App]:
    """Apps do menu Iniciar, Win32 e da Loja, pelo shell:AppsFolder."""
    import comtypes  # type: ignore
    import comtypes.client  # type: ignore

    comtypes.CoInitialize()
    try:
        shell = comtypes.client.CreateObject("Shell.Application")
        itens = shell.NameSpace("shell:AppsFolder").Items()
        apps = []
        for i in range(int(itens.Count)):
            item = itens.Item(i)
            nome, ident = str(item.Name or "").strip(), str(item.Path or "").strip()
            if not nome or not ident or ident.lower().startswith(("http://", "https://")):
                continue
            exe = os.path.basename(ident).lower() if ident.lower().endswith(".exe") else ""
            apps.append(App(nome, ident, exe))
        return apps
    finally:
        try:
            comtypes.CoUninitialize()
        except Exception:  # noqa: BLE001
            pass


def apps_instalados(forcar: bool = False) -> list[App]:
    if os.name != "nt":
        return []
    with _trava:
        if not forcar and _cache["apps"] and time.monotonic() - _cache["quando"] < CACHE_SEGUNDOS:
            return list(_cache["apps"])
        try:
            apps = _ler_apps_folder()
        except Exception as exc:  # noqa: BLE001
            print(f"[JANELAS] não consegui ler os apps instalados: {exc}")
            apps = list(_cache["apps"])
        _cache.update(quando=time.monotonic(), apps=apps)
        return list(apps)


def resolver_app(nome: str, apps: Optional[list[App]] = None) -> tuple[Optional[App], list[App]]:
    """Acha o app pelo nome. Devolve (app, []) se único, ou (None, candidatos) se ambíguo.

    Ordem: nome igual > apelido > nome que começa com o pedido > palavras do
    pedido todas no nome. Nunca escolhe entre dois candidatos do mesmo nível.
    """
    apps = apps_instalados() if apps is None else apps
    chave = _normalizar(nome)
    if not chave:
        return None, []
    chave = _normalizar(APELIDOS.get(chave, chave))
    nomes = [(_normalizar(a.nome), a) for a in apps]
    for regra in (
        lambda n: n == chave,
        lambda n: n.startswith(chave + " ") and len(chave) >= 3,
        lambda n: all(p in n.split() for p in chave.split()),
    ):
        achados = [a for n, a in nomes if regra(n)]
        # "Steam" bate com "Steam" e com "Steam Support Center": o nome igual ganha antes.
        if len(achados) == 1:
            return achados[0], []
        if len(achados) > 1:
            curtos = sorted(achados, key=lambda a: len(a.nome))
            if len(_normalizar(curtos[0].nome)) < len(_normalizar(curtos[1].nome)) and \
                    _normalizar(curtos[0].nome) == chave:
                return curtos[0], []
            return None, achados[:8]
    return None, []


def bloqueado(nome: str) -> bool:
    chave = _normalizar(nome)
    chave = _normalizar(APELIDOS.get(chave, chave))  # "cmd" é o prompt de comando
    # Palavra inteira em qualquer posição: "Windows PowerShell" também é bloqueado.
    return any(f" {b} " in f" {chave} " for b in map(_normalizar, BLOQUEADOS))


# ── janelas ─────────────────────────────────────────────────────────

def _user32():
    from ctypes import wintypes
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.IsWindowVisible.argtypes = [wintypes.HWND]
    u.IsIconic.argtypes = [wintypes.HWND]
    u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetWindow.restype = wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    u.GetWindowThreadProcessId.restype = wintypes.DWORD
    u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.SetForegroundWindow.argtypes = [wintypes.HWND]
    u.BringWindowToTop.argtypes = [wintypes.HWND]
    u.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
    u.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    return u


def _nome_processo(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    h = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        tamanho = ctypes.c_ulong(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(tamanho)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def _escondida_pelo_dwm(hwnd) -> bool:
    """Apps UWP suspensos (Configurações, Entrada do Windows) ficam "visíveis", mas ocultos."""
    try:
        valor = ctypes.c_int(0)
        ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(hwnd), 14,  # DWMWA_CLOAKED
                                                   ctypes.byref(valor), ctypes.sizeof(valor))
        return bool(valor.value)
    except Exception:  # noqa: BLE001
        return False


def janelas_abertas() -> list[Janela]:
    """Janelas de primeiro nível visíveis, com título, que aparecem na barra de tarefas."""
    if os.name != "nt":
        return []
    from ctypes import wintypes
    u = _user32()
    achadas: list[Janela] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visitar(hwnd, _):
        try:
            if not u.IsWindowVisible(hwnd) or u.GetWindow(hwnd, 4):  # GW_OWNER: diálogos ficam de fora
                return True
            estilo_ex = u.GetWindowLongW(hwnd, -20)
            if estilo_ex & 0x80 and not estilo_ex & 0x40000:  # toolwindow sem appwindow
                return True
            n = u.GetWindowTextLengthW(hwnd)
            if n <= 0 or _escondida_pelo_dwm(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            r = wintypes.RECT()
            u.GetWindowRect(hwnd, ctypes.byref(r))
            achadas.append(Janela(int(hwnd), buf.value, int(pid.value), _nome_processo(pid.value),
                                  bool(u.IsIconic(hwnd)),
                                  max(0, r.right - r.left) * max(0, r.bottom - r.top)))
        except Exception:  # noqa: BLE001
            pass
        return True

    u.EnumWindows(visitar, 0)
    # Janelas da própria Emily e do overlay nunca são alvo.
    proprio = os.getpid()
    return [j for j in achadas if j.pid != proprio and j.processo not in {"emily.exe", "textinputhost.exe"}
            and j.titulo not in {"Emily cursor", "Program Manager"}]


def janelas_do_app(app_ou_nome, janelas: Optional[list[Janela]] = None) -> list[Janela]:
    """Janelas abertas que pertencem a um app (pelo processo) ou cujo título cita o nome."""
    janelas = janelas_abertas() if janelas is None else janelas
    nome = app_ou_nome.nome if isinstance(app_ou_nome, App) else str(app_ou_nome or "")
    chave = _normalizar(APELIDOS.get(_normalizar(nome), nome))
    processos = set(PROCESSOS.get(chave, ()))
    if isinstance(app_ou_nome, App) and app_ou_nome.exe:
        processos.add(app_ou_nome.exe)
    if processos:
        por_processo = [j for j in janelas if j.processo in processos]
        if por_processo:
            return sorted(por_processo, key=lambda j: -j.area)
    palavras = [p for p in chave.split() if len(p) > 2]
    if not palavras:
        return []
    return sorted([j for j in janelas if all(p in _normalizar(j.titulo) for p in palavras)],
                  key=lambda j: -j.area)


def janela_em_foco() -> int:
    if os.name != "nt":
        return 0
    return int(_user32().GetForegroundWindow() or 0)


def trazer_para_frente(hwnd: int, tempo: float = 1.5) -> bool:
    """Restaura se minimizada e põe a janela em primeiro plano. True se confirmou.

    O Windows bloqueia SetForegroundWindow vindo de um processo em segundo plano.
    A sequência é a mesma que aparece nas strings do helper do ChatGPT:
    ShowWindow(SW_RESTORE), AttachThreadInput com a thread da janela da frente,
    BringWindowToTop + SetForegroundWindow e, se ainda não pegou, um toque de
    Alt (keybd_event) e SwitchToThisWindow.
    """
    if os.name != "nt" or not hwnd:
        return False
    u = _user32()
    kernel32 = ctypes.windll.kernel32
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)  # SW_RESTORE
    if int(u.GetForegroundWindow() or 0) == int(hwnd):
        return True
    frente = u.GetForegroundWindow()
    thread_frente = u.GetWindowThreadProcessId(frente, None) if frente else 0
    thread_minha = kernel32.GetCurrentThreadId()
    ligou = bool(thread_frente and thread_frente != thread_minha
                 and u.AttachThreadInput(thread_minha, thread_frente, True))
    try:
        u.BringWindowToTop(hwnd)
        u.SetForegroundWindow(hwnd)
    finally:
        if ligou:
            u.AttachThreadInput(thread_minha, thread_frente, False)
    limite = time.monotonic() + tempo
    tentou_alt = False
    while time.monotonic() < limite:
        if int(u.GetForegroundWindow() or 0) == int(hwnd):
            return True
        if not tentou_alt:
            tentou_alt = True
            u.keybd_event(0x12, 0, 0, 0)        # Alt pressionado libera o foreground lock
            u.keybd_event(0x12, 0, 0x0002, 0)   # e solto logo em seguida
            u.SetForegroundWindow(hwnd)
            u.SwitchToThisWindow(hwnd, True)
        time.sleep(0.05)
    return int(u.GetForegroundWindow() or 0) == int(hwnd)


def area_da_janela(hwnd: int) -> Optional[tuple[int, int, int, int]]:
    """(esquerda, topo, largura, altura) da janela, em pixels físicos."""
    if os.name != "nt" or not hwnd:
        return None
    from ctypes import wintypes
    r = wintypes.RECT()
    if not _user32().GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return r.left, r.top, r.right - r.left, r.bottom - r.top


# ── abrir ───────────────────────────────────────────────────────────

@dataclass
class ResultadoAbrir:
    ok: bool
    mensagem: str
    janela: Optional[Janela] = None
    candidatos: list[App] = field(default_factory=list)


def _lancar(app: App) -> None:
    """Abre pelo identificador do menu Iniciar, que funciona para Win32 e para a Loja."""
    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app.id}"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def abrir_ou_focar(nome: str, *, cancelar: Optional[threading.Event] = None,
                   tempo: float = TEMPO_ABRIR) -> ResultadoAbrir:
    """Traz para a frente a janela do app; se ele não estiver aberto, abre e espera a janela."""
    if os.name != "nt":
        return ResultadoAbrir(False, "só disponível no Windows")
    if bloqueado(nome):
        return ResultadoAbrir(False, f"'{nome}' fica fora do agente visual por segurança")
    app, candidatos = resolver_app(nome)
    if app is not None and bloqueado(app.nome):
        return ResultadoAbrir(False, f"'{app.nome}' fica fora do agente visual por segurança")
    abertas = janelas_abertas()
    existentes = janelas_do_app(app or nome, abertas)
    if existentes:
        janela = existentes[0]
        if trazer_para_frente(janela.hwnd):
            return ResultadoAbrir(True, f"'{janela.titulo}' já estava aberta e veio para a frente", janela)
        return ResultadoAbrir(False, f"'{janela.titulo}' está aberta, mas o Windows não deixou trazê-la "
                                     "para a frente; clique nela na barra de tarefas", janela)
    if app is None:
        if candidatos:
            nomes = ", ".join(f"'{c.nome}'" for c in candidatos)
            return ResultadoAbrir(False, f"'{nome}' é ambíguo; use um destes nomes: {nomes}",
                                  candidatos=candidatos)
        return ResultadoAbrir(False, f"não achei '{nome}' entre os apps instalados; use "
                                     "listar_apps para ver os nomes exatos")
    antes = {j.hwnd for j in abertas}
    try:
        _lancar(app)
    except OSError as exc:
        return ResultadoAbrir(False, f"não consegui abrir '{app.nome}': {exc}")
    limite = time.monotonic() + tempo
    while time.monotonic() < limite:
        if cancelar is not None and cancelar.wait(0.4):
            return ResultadoAbrir(False, "cancelado enquanto o app abria")
        if cancelar is None:
            time.sleep(0.4)
        agora = janelas_abertas()
        novas = [j for j in janelas_do_app(app, agora) if j.hwnd not in antes] or \
                [j for j in janelas_do_app(app, agora)]
        if novas:
            janela = novas[0]
            # O app pode abrir atrás: puxa para a frente antes de entregar.
            trazer_para_frente(janela.hwnd)
            return ResultadoAbrir(True, f"abri '{app.nome}' ('{janela.titulo}')", janela)
    return ResultadoAbrir(False, f"pedi para abrir '{app.nome}', mas nenhuma janela apareceu em "
                                 f"{int(tempo)} s; olhe a tela antes de tentar de novo")


def listar_apps_texto(filtro: str = "", limite: int = 40) -> str:
    """Lista curta para o modelo: apps instalados (com filtro) e janelas abertas."""
    chave = _normalizar(filtro)
    apps = [a for a in apps_instalados() if not chave or chave in _normalizar(a.nome)]
    abertas = janelas_abertas()
    linhas = ["JANELAS ABERTAS:"] + [f"- {j.titulo} ({j.processo})" for j in abertas[:20]]
    linhas.append(f"APPS INSTALADOS{' com ' + repr(filtro) if filtro else ''} ({len(apps)}):")
    linhas += [f"- {a.nome}" for a in sorted(apps, key=lambda a: a.nome.casefold())[:limite]]
    if len(apps) > limite:
        linhas.append(f"... e mais {len(apps) - limite}; use um filtro")
    return "\n".join(linhas)
