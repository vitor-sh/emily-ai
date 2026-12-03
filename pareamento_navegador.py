"""Credencial da extensão vinculada à conta local do Windows."""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile


def _caminho() -> Path:
    base = os.getenv("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Emily" / "estado" / "navegador-pareamento.secret"


def ler() -> str:
    try:
        chave = _caminho().read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""
    return chave if re.fullmatch(r"[A-Za-z0-9_-]{43}", chave) else ""


def obter_ou_criar() -> str:
    chave = ler()
    if chave:
        return chave
    destino = _caminho()
    destino.parent.mkdir(parents=True, exist_ok=True)
    chave = secrets.token_urlsafe(32)
    with NamedTemporaryFile(mode="w", encoding="ascii", dir=destino.parent, delete=False) as f:
        temporario = Path(f.name)
        f.write(chave)
    try:
        try:
            os.link(temporario, destino)
        except FileExistsError:
            chave = ler()
            if not chave:
                raise OSError("Não consegui ler a credencial local da extensão.") from None
        return chave
    finally:
        temporario.unlink(missing_ok=True)
