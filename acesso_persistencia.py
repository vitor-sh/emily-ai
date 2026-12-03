"""Persistência da senha mestra na Credencial do Windows, por usuário.

Nenhuma senha ou credencial descriptografada é gravada em arquivos ou logs.
O módulo usa apenas ctypes; erros de acesso ao cofre fazem o login normal
continuar disponível, sem impedir a abertura da Emily.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import getpass
import os

_ALVO = "Emily/AcessoPrivado"
_ALVO_OMNIROUTE = "Emily/OmniRouteCodex"
_TIPO_GENERICO = 1
_PERSISTIR_NESTE_PC = 2
_TAMANHO_MAXIMO = 2560


class _CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _api():
    if os.name != "nt":
        return None
    try:
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredReadW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIAL)),
        ]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIAL), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        return api
    except (OSError, AttributeError):
        return None


def guardar_senha(senha: str) -> bool:
    """Salva somente neste cofre/usuário; nunca devolve nem registra o valor."""
    return _guardar_credencial(_ALVO, senha, "Senha mestra da Emily · perfil privado")


def guardar_chave_omniroute(chave: str) -> bool:
    return _guardar_credencial(_ALVO_OMNIROUTE, chave, "Chave local OpenAI Codex da Emily")


def _guardar_credencial(alvo: str, senha: str, comentario: str) -> bool:
    if not isinstance(senha, str) or not senha:
        return False
    try:
        dados = senha.encode("utf-16-le")
        if not dados or len(dados) > _TAMANHO_MAXIMO:
            return False
        api = _api()
        if api is None:
            return False
        buffer = (ctypes.c_ubyte * len(dados)).from_buffer_copy(dados)
        try:
            usuario = getpass.getuser()
        except Exception:
            usuario = None
        credencial = _CREDENTIAL(
            Flags=0,
            Type=_TIPO_GENERICO,
            TargetName=alvo,
            Comment=comentario,
            CredentialBlobSize=len(dados),
            CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
            Persist=_PERSISTIR_NESTE_PC,
            AttributeCount=0,
            Attributes=None,
            TargetAlias=None,
            UserName=usuario,
        )
        return bool(api.CredWriteW(ctypes.byref(credencial), 0))
    except (OSError, TypeError, ValueError, ctypes.ArgumentError):
        return False


def ler_senha() -> str | None:
    """Lê a senha apenas em memória. Falha/ausência significa pedir login."""
    return _ler_credencial(_ALVO)


def ler_chave_omniroute() -> str | None:
    return _ler_credencial(_ALVO_OMNIROUTE)


def _ler_credencial(alvo: str) -> str | None:
    api = _api()
    if api is None:
        return None
    ponteiro = ctypes.POINTER(_CREDENTIAL)()
    try:
        if not api.CredReadW(alvo, _TIPO_GENERICO, 0, ctypes.byref(ponteiro)):
            return None
        tamanho = int(ponteiro.contents.CredentialBlobSize)
        if tamanho <= 0 or tamanho > _TAMANHO_MAXIMO or tamanho % 2:
            return None
        dados = ctypes.string_at(ponteiro.contents.CredentialBlob, tamanho)
        senha = dados.decode("utf-16-le").rstrip("\x00")
        return senha or None
    except (OSError, UnicodeError, ValueError, TypeError, ctypes.ArgumentError):
        return None
    finally:
        if ponteiro:
            try:
                api.CredFree(ponteiro)
            except (OSError, TypeError, ctypes.ArgumentError):
                pass


def apagar_senha() -> bool:
    """Remove a credencial deste perfil; usado quando ela deixa de ser válida."""
    api = _api()
    if api is None:
        return False
    try:
        return bool(api.CredDeleteW(_ALVO, _TIPO_GENERICO, 0))
    except (OSError, TypeError, ValueError, ctypes.ArgumentError):
        return False
