"""Inicia o gateway permanente pelo mesmo Emily.exe empacotado."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import sys


ESPERA_REINICIO = 3.0
_MUTEX = "Local\\EmilyGatewaySupervisor"


# No Windows não existe systemd: --gateway sobe um supervisor (um por sessão,
# via mutex) que roda o gateway num processo filho (--gateway-filho) e o
# religa 3 s depois se cair, igual ao Restart=always do emily-gateway.service.
# O arquivo de pausa deixa parar o gateway sem o supervisor religar.
def pasta_estado() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    pasta = Path(base) / "Emily" / "estado"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _arquivo_pid() -> Path:
    return pasta_estado() / "gateway.pid"


def _arquivo_pausa() -> Path:
    return pasta_estado() / "gateway.pausado"


def _arquivo_saida() -> Path:
    return pasta_estado() / "gateway.encerrar"


def _arquivo_supervisor() -> Path:
    return pasta_estado() / "gateway.supervisor.pid"


def _comando_filho() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--gateway-filho"]
    bootstrap = Path(__file__).resolve().parent / "emily_bootstrap.py"
    return [sys.executable, str(bootstrap), "--gateway-filho"]


def _pegar_mutex():
    """Devolve o handle do mutex, ou None se outro supervisor já roda."""
    import ctypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    handle = kernel32.CreateMutexW(None, False, _MUTEX)
    if not handle or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return handle


def _pid_filho() -> int:
    try:
        return int(_arquivo_pid().read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return 0


def _matar_filho() -> bool:
    from platform_compat import pid_vivo
    pid = _pid_filho()
    if pid <= 0 or not pid_vivo(pid):
        return False
    import subprocess
    resultado = subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=15, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return resultado.returncode == 0


def gateway_ativo() -> bool:
    from platform_compat import pid_vivo
    pid = _pid_filho()
    return pid > 0 and pid_vivo(pid) and not _arquivo_pausa().exists()


def reiniciar_gateway() -> bool:
    """Derruba o processo do gateway; o supervisor sobe outro em 3 s."""
    _arquivo_pausa().unlink(missing_ok=True)
    return _matar_filho()


def parar_gateway() -> bool:
    """Pausa o gateway até iniciar_gateway(); o supervisor não religa."""
    _arquivo_pausa().write_text("1", encoding="utf-8")
    _matar_filho()
    return not gateway_ativo()


def iniciar_gateway() -> bool:
    _arquivo_pausa().unlink(missing_ok=True)
    return True


def iniciar_da_janela() -> None:
    """Religa o gateway após uma saída completa do aplicativo."""
    import subprocess

    if not _arquivo_saida().exists():
        return
    _arquivo_saida().unlink(missing_ok=True)
    subprocess.Popen([sys.executable, "--gateway"],
                     creationflags=subprocess.CREATE_NO_WINDOW)


def encerrar_com_janela() -> None:
    """Solicita o encerramento do supervisor e aguarda o filho parar."""
    import time

    _arquivo_saida().touch()
    limite = time.monotonic() + 5
    while _arquivo_supervisor().exists() and time.monotonic() < limite:
        time.sleep(0.1)


def _aguardar_filho(processo, saida: Path) -> int:
    import subprocess

    while not saida.exists():
        try:
            return processo.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
    if processo.poll() is None:
        processo.terminate()
    return processo.wait(timeout=3)


def supervisionar(*, popen=None, dormir=None, voltas: int | None = None) -> int:
    """Mantém o gateway vivo. ``voltas`` limita o laço (só para testes)."""
    import subprocess
    import time
    popen = popen or subprocess.Popen
    dormir = dormir or time.sleep
    mutex = None
    saida = _arquivo_saida()
    if voltas is None:
        mutex = _pegar_mutex()
        if mutex is None:
            print("[GATEWAY] supervisor já está rodando nesta sessão")
            return 0
    try:
        if mutex:
            _arquivo_supervisor().write_text(str(os.getpid()), encoding="utf-8")
            try:
                import codigo_windows
                codigo_windows.iniciar_em_segundo_plano()
            except Exception as erro:
                print(f"[CODIGO] sincronia do código não iniciou: {type(erro).__name__}")
        feitas = 0
        while not saida.exists() and (voltas is None or feitas < voltas):
            feitas += 1
            if _arquivo_pausa().exists():
                dormir(1.0)
                continue
            processo = popen(_comando_filho(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _arquivo_pid().write_text(str(processo.pid), encoding="utf-8")
            codigo = _aguardar_filho(processo, saida) if mutex else processo.wait()
            if saida.exists():
                break
            print(f"[GATEWAY] processo saiu com código {codigo}; religando em {ESPERA_REINICIO:.0f} s")
            dormir(ESPERA_REINICIO)
    finally:
        if mutex:
            _arquivo_pid().unlink(missing_ok=True)
            _arquivo_supervisor().unlink(missing_ok=True)
    return 0


def iniciar(validar: bool = False) -> None:
    raiz = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    pasta = raiz / "emily-gateway-service"
    if not pasta.is_dir():
        raise RuntimeError("gateway não entrou no pacote")
    sys.path.insert(0, str(pasta))
    spec = importlib.util.spec_from_file_location("emily_gateway_runtime", pasta / "emily_gateway.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("não consegui carregar o gateway")
    modulo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    modulo._ler_env()
    if validar:
        return
    modulo.APP.run(host="0.0.0.0", port=modulo.PORTA,
                   debug=False, use_reloader=False, threaded=True)
