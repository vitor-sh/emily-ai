"""Desbloqueio automático do perfil privado com DPAPI da conta Windows.

A senha mestra nunca é salva. Depois do primeiro desbloqueio, as credenciais já
cifradas do instalador são protegidas novamente pelo Windows para ESTA conta.
Sair remove essa cópia local, sem apagar conversas ou memórias dos perfis.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
from pathlib import Path

_UI_FORBIDDEN = 0x01
_ENTROPIA = b"Emily.Windows.PerfilPrivado.DPAPI.v1"


class DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _arquivo() -> Path:
    return Path(os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Emily" / "perfil-privado.windows"


def _blob(conteudo: bytes) -> tuple[DATA_BLOB, ctypes.Array]:
    memoria = ctypes.create_string_buffer(conteudo, len(conteudo))
    return DATA_BLOB(len(conteudo), ctypes.cast(memoria, ctypes.POINTER(ctypes.c_byte))), memoria


def _proteger(conteudo: bytes, desproteger: bool) -> bytes:
    if os.name != "nt":
        raise RuntimeError("O desbloqueio automático usa a proteção da conta Windows.")
    entrada, memoria = _blob(conteudo)
    entropia, memoria_entropia = _blob(_ENTROPIA)
    saida = DATA_BLOB()
    funcao = ctypes.windll.crypt32.CryptUnprotectData if desproteger else ctypes.windll.crypt32.CryptProtectData
    if not funcao(ctypes.byref(entrada), None, ctypes.byref(entropia), None, None,
                  _UI_FORBIDDEN, ctypes.byref(saida)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(saida.pbData)
        # As referências continuam vivas até o fim da chamada ao Windows.
        _ = memoria, memoria_entropia


def guardar(segredo: bytes) -> None:
    if not isinstance(segredo, bytes) or not segredo or len(segredo) > 128_000:
        raise ValueError("Credencial privada inválida para proteger.")
    protegido = _proteger(segredo, False)
    caminho = _arquivo()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".tmp")
    try:
        temporario.write_bytes(protegido)
        os.replace(temporario, caminho)
    finally:
        temporario.unlink(missing_ok=True)


def carregar() -> bytes | None:
    caminho = _arquivo()
    try:
        if caminho.stat().st_size > 256_000:
            raise ValueError("Cópia protegida grande demais.")
        conteudo = _proteger(caminho.read_bytes(), True)
        if not conteudo:
            raise ValueError("Cópia protegida vazia.")
        return conteudo
    except (OSError, ValueError, TypeError):
        try:
            caminho.unlink()
        except OSError:
            pass
        return None


def apagar() -> None:
    try:
        _arquivo().unlink()
    except FileNotFoundError:
        pass
