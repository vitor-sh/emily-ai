"""Executa o OmniRoute local como serviço filho da janela da Emily no Windows."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
from pathlib import Path
import shutil
import socket
import subprocess

_PORTA = 20128
_job = None
_processo = None

# O CLI pode iniciar o servidor logo depois de importar. A entrada aguarda
# o pipe para garantir que o Windows já associou o processo ao job.
_INICIAR_CLI = """
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
if (readFileSync(0, 'utf8') === 'start') {
    await import(pathToFileURL(process.argv[1]).href);
}
"""


class _LimitesBasicos(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _LimitesEstendidos(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _LimitesBasicos),
        ("IoInfo", ctypes.c_ulonglong * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _api_jobs():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    return kernel


def _porta_ocupada() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", _PORTA), timeout=0.3):
            return True
    except OSError:
        return False


_VERSAO_GPT62 = (0, 166, 0)


def _versao_codex_omniroute(cli: Path) -> str | None:
    """Ajusta o padrão de compatibilidade nas versões antigas do gateway."""
    definida = os.getenv("CODEX_CLIENT_VERSION", "").strip()
    if re.fullmatch(r"\d+\.\d+\.\d+", definida):
        return definida
    raiz = cli.parent.parent
    legado = Path.home() / ".omniroute"
    perfil = legado if legado.is_dir() else Path(os.environ["APPDATA"]) / "omniroute"
    try:
        config = perfil / ".env"
        if config.is_file() and re.search(r"^\s*(?:export\s+)?CODEX_CLIENT_VERSION\s*=",
                                           config.read_text(encoding="utf-8-sig"), re.MULTILINE):
            return None  # O CLI lê a escolha do operador.
        codigo = (raiz / "src/shared/constants/codexClient.ts").read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    padrao = re.search(r'DEFAULT_CODEX_CLIENT_VERSION\s*=\s*"(\d+)\.(\d+)\.(\d+)"', codigo)
    if padrao and tuple(map(int, padrao.groups())) < _VERSAO_GPT62:
        return ".".join(map(str, _VERSAO_GPT62))
    return None


def iniciar() -> bool:
    """Liga o CLI sem console, com todos os filhos vinculados à janela."""
    global _job, _processo
    if os.name != "nt" or _job is not None:
        return False
    appdata = os.getenv("APPDATA")
    node = shutil.which("node.exe")
    if not appdata or not node:
        print("[OMNIROUTE] Node.js ou APPDATA não encontrado")
        return False
    cli = Path(appdata) / "npm" / "node_modules" / "omniroute" / "bin" / "omniroute.mjs"
    if not cli.is_file():
        print("[OMNIROUTE] CLI local não encontrado")
        return False

    kernel = _api_jobs()
    job = kernel.CreateJobObjectW(None, rf"Local\EmilyOmniRoute{_PORTA}")
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel.CloseHandle(job)
        return False

    processo = None
    try:
        if _porta_ocupada():
            print(f"[OMNIROUTE] porta {_PORTA} já ocupada por outra instância")
            return False
        limites = _LimitesEstendidos()
        limites.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, ctypes.byref(limites),
                                               ctypes.sizeof(limites)):
            raise ctypes.WinError(ctypes.get_last_error())

        # A Emily carrega credenciais de outros serviços no ambiente. O filho
        # só recebe os caminhos do Windows e usa a própria configuração.
        nomes = {
            "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
            "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "PROGRAMDATA",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "TEMP", "TMP",
            "USERNAME", "USERDOMAIN", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS",
        }
        ambiente = {k: v for k, v in os.environ.items() if k.upper() in nomes}
        ambiente["OMNIROUTE_SERVER_HOST"] = "127.0.0.1"
        if versao := _versao_codex_omniroute(cli):
            ambiente["CODEX_CLIENT_VERSION"] = versao
        processo = subprocess.Popen(
            [node, "--input-type=module", "-e", _INICIAR_CLI, str(cli),
             "serve", "--port", str(_PORTA), "--no-open", "--no-tray"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            cwd=Path.home(), env=ambiente, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        with processo.stdin as entrada:
            if not kernel.AssignProcessToJobObject(job, int(processo._handle)):
                raise ctypes.WinError(ctypes.get_last_error())
            entrada.write(b"start")
        _job, _processo = job, processo
        print(f"[OMNIROUTE] iniciado em segundo plano (PID {processo.pid})")
        return True
    finally:
        if _job != job:
            kernel.CloseHandle(job)
            if processo is not None and processo.poll() is None:
                processo.kill()
