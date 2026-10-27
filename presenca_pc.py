"""Presença do Vitor no PC: decide se um aviso sai por voz no PC ou no celular.

Conta como presença:
- teclado e mouse FÍSICOS (evdev). O dispositivo virtual do ydotool, que o agente
  visual usa para clicar e digitar, fica de fora: mexida do agente não é mexida dele;
- mídia tocando (playerctl: YouTube, Spotify, qualquer player MPRIS). Pausada não conta;
- falar ou escrever para a Emily (registrar_uso_emily).
Notificação do sistema, janela abrindo sozinha e o próprio agente não geram nada disso.
Sem permissão de ler /dev/input, sobram mídia e uso da Emily.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from typing import Callable, Optional

# Uma regra só pra tudo (avisos, perguntas, permissões, novidades): mexeu no
# teclado/mouse, tem mídia tocando ou falou com a Emily nos últimos 20 s.
JANELA_S = float(os.getenv("EMILY_PRESENCA_JANELA_S", "20"))
# Curto para a mídia pausada deixar de contar logo (pausa + 20 s = ausente).
INTERVALO_MIDIA_S = 5.0
RESCAN_DISPOSITIVOS_S = 60.0
_IGNORADOS = ("ydotoold", "video bus", "power button", "sleep button", "pc speaker")

_lock = threading.Lock()
_ultima_entrada = 0.0
_ultima_midia = 0.0
_ultimo_uso_emily = 0.0
_iniciado = False
_entrada_disponivel: Optional[bool] = None
_midia_disponivel: Optional[bool] = None


def registrar_uso_emily(quando: Optional[float] = None) -> None:
    global _ultimo_uso_emily
    with _lock:
        _ultimo_uso_emily = max(_ultimo_uso_emily, quando or time.time())


def registrar_entrada(quando: Optional[float] = None) -> None:
    global _ultima_entrada
    with _lock:
        _ultima_entrada = max(_ultima_entrada, quando or time.time())


def registrar_midia(quando: Optional[float] = None) -> None:
    global _ultima_midia
    with _lock:
        _ultima_midia = max(_ultima_midia, quando or time.time())


def ultima_atividade() -> float:
    with _lock:
        return max(_ultima_entrada, _ultima_midia, _ultimo_uso_emily)


def segundos_sem_mexer(agora: Optional[float] = None) -> Optional[float]:
    """Há quanto tempo não há sinal dele: teclado/mouse, mídia tocando ou fala com a Emily.

    Mídia tocando CONTA como presença: o Vitor pausa vídeo e música quando sai
    e deixa rodando quando está perto. None = nunca houve atividade nesta sessão.
    """
    with _lock:
        ultimo = max(_ultima_entrada, _ultima_midia, _ultimo_uso_emily)
    if not ultimo:
        return None
    return max(0.0, (agora or time.time()) - ultimo)


def ativo(agora: Optional[float] = None, janela: Optional[float] = None) -> bool:
    """O Vitor mexeu no PC (ou tem mídia tocando) nos últimos `janela` segundos?"""
    ultimo = ultima_atividade()
    if not ultimo:
        return False
    return (agora or time.time()) - ultimo <= (JANELA_S if janela is None else janela)


def estado() -> dict:
    agora = time.time()
    with _lock:
        fontes = {"entrada": _ultima_entrada, "midia": _ultima_midia, "emily": _ultimo_uso_emily}
    ultimo = max(fontes.values())
    return {
        "ativo": ativo(agora),
        "segundos_sem_atividade": round(agora - ultimo) if ultimo else None,
        "janela_s": JANELA_S,
        "fontes": {k: (round(agora - v) if v else None) for k, v in fontes.items()},
        "entrada_disponivel": _entrada_disponivel,
        "midia_disponivel": _midia_disponivel,
    }


# ── Leitura de teclado e mouse ────────────────────────────────────────

def dispositivo_do_usuario(nome: str, tem_teclas: bool, tem_movimento: bool) -> bool:
    """Teclado/mouse de gente; o virtual do agente visual e botões do sistema ficam de fora."""
    baixo = (nome or "").lower()
    if any(ignorado in baixo for ignorado in _IGNORADOS):
        return False
    return tem_teclas or tem_movimento


def _abrir_dispositivos(evdev) -> dict:
    abertos = {}
    for caminho in evdev.list_devices():
        try:
            dev = evdev.InputDevice(caminho)
            caps = dev.capabilities()
            ec = evdev.ecodes
            if dispositivo_do_usuario(dev.name, ec.EV_KEY in caps,
                                      ec.EV_REL in caps or ec.EV_ABS in caps):
                abertos[dev.fd] = dev
            else:
                dev.close()
        except OSError:
            continue
    return abertos


def _laco_entrada() -> None:
    global _entrada_disponivel
    if os.name == "nt":
        _laco_entrada_windows()
        return
    try:
        import evdev
        import select
    except ImportError:
        _entrada_disponivel = False
        print("[PRESENCA] evdev indisponível: só mídia e uso da Emily contam como presença")
        return
    tipos = {evdev.ecodes.EV_KEY, evdev.ecodes.EV_REL, evdev.ecodes.EV_ABS}
    dispositivos: dict = {}
    proximo_scan = 0.0
    while True:
        if time.monotonic() >= proximo_scan:
            for dev in dispositivos.values():
                try:
                    dev.close()
                except OSError:
                    pass
            dispositivos = _abrir_dispositivos(evdev)
            proximo_scan = time.monotonic() + RESCAN_DISPOSITIVOS_S
            if _entrada_disponivel is None:
                _entrada_disponivel = bool(dispositivos)
                if not dispositivos:
                    print("[PRESENCA] sem acesso ao teclado/mouse (grupo input?): "
                          "só mídia e uso da Emily contam como presença")
        if not dispositivos:
            time.sleep(RESCAN_DISPOSITIVOS_S)
            continue
        try:
            prontos, _, _ = select.select(list(dispositivos), [], [], 5.0)
        except (OSError, ValueError):
            proximo_scan = 0.0
            continue
        for fd in prontos:
            dev = dispositivos.get(fd)
            try:
                if any(evento.type in tipos for evento in dev.read()):
                    registrar_entrada()
            except (OSError, AttributeError):
                proximo_scan = 0.0      # desplugou: reabre no próximo giro


# ── Mídia tocando ─────────────────────────────────────────────────────

def _ms_desde_ultima_entrada_windows() -> Optional[float]:
    """Milissegundos desde a última entrada de teclado/mouse (GetLastInputInfo)."""
    try:
        import ctypes
        from ctypes import wintypes

        class _LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        agora = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
        return float((agora - info.dwTime) & 0xFFFFFFFF)
    except (AttributeError, OSError, ImportError):
        return None


def _laco_entrada_windows() -> None:
    """No Windows não tem evdev: usa o relógio da última entrada do sistema.
    Limite: entrada injetada pelo agente visual (SendInput) também conta."""
    global _entrada_disponivel
    _entrada_disponivel = _ms_desde_ultima_entrada_windows() is not None
    if not _entrada_disponivel:
        print("[PRESENCA] GetLastInputInfo indisponível: só mídia e uso da Emily contam")
        return
    while True:
        ms = _ms_desde_ultima_entrada_windows()
        if ms is not None and ms < 60 * 60 * 1000:
            registrar_entrada(time.time() - ms / 1000.0)
        time.sleep(2.0)


def _midia_tocando_windows() -> Optional[bool]:
    """Sessões de mídia do Windows (SMTC). None quando o pacote winrt não existe."""
    try:
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as _Gerente,
            GlobalSystemMediaTransportControlsSessionPlaybackStatus as _Status,
        )
    except ImportError:
        return None
    try:
        import asyncio

        async def _consulta() -> bool:
            gerente = await _Gerente.request_async()
            for sessao in gerente.get_sessions():
                info = sessao.get_playback_info()
                if info is not None and info.playback_status == _Status.PLAYING:
                    return True
            return False

        return asyncio.run(_consulta())
    except Exception:
        return False


def midia_tocando(rodar: Optional[Callable[..., subprocess.CompletedProcess]] = None) -> bool:
    if os.name == "nt" and rodar is None:
        return bool(_midia_tocando_windows())
    if not shutil.which("playerctl") and rodar is None:
        return False
    try:
        saida = (rodar or subprocess.run)(["playerctl", "--all-players", "status"],
                                          capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return any(linha.strip().lower() == "playing" for linha in (saida or "").splitlines())


def _laco_midia() -> None:
    global _midia_disponivel
    if os.name == "nt":
        _midia_disponivel = _midia_tocando_windows() is not None
    else:
        _midia_disponivel = bool(shutil.which("playerctl"))
    if not _midia_disponivel:
        return
    while True:
        if midia_tocando():
            registrar_midia()
        time.sleep(INTERVALO_MIDIA_S)


def iniciar() -> None:
    """Liga a observação uma vez por processo (só no PC, nunca na Oracle)."""
    global _iniciado
    with _lock:
        if _iniciado or os.getenv("EMILY_RUNTIME_CLOUD") == "1":
            return
        _iniciado = True
    threading.Thread(target=_laco_entrada, name="presenca-entrada", daemon=True).start()
    threading.Thread(target=_laco_midia, name="presenca-midia", daemon=True).start()


# ── Aviso no celular pelo gateway do PC ───────────────────────────────

def avisar_celular(texto: str, titulo: str = "Emily", *, falar: bool = True) -> bool:
    """Push no celular. falar=True: notificação + voz; False: só a notificação."""
    try:
        import requests
        import emily_remote
        token = emily_remote._token_gateway()
        if not token or not (texto or "").strip():
            return False
        porta = os.getenv("EMILY_GATEWAY_PORTA", "5000")
        resposta = requests.post(f"http://127.0.0.1:{porta}/android/push/send",
                                 headers={"Authorization": "Bearer " + token},
                                 json={"titulo": titulo[:100], "texto": texto[:900], "falar": bool(falar)},
                                 timeout=(3, 20))
        if not resposta.ok:
            print(f"[PRESENCA] push no celular recusado: HTTP {resposta.status_code}")
        return resposta.ok
    except Exception as exc:  # noqa: BLE001 - aviso é extra
        print(f"[PRESENCA] push no celular falhou: {type(exc).__name__}: {exc}")
        return False
