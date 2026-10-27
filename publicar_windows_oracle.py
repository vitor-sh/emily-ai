#!/usr/bin/env python3
"""Espelha na Oracle o instalador e o pacote de código do Windows publicados aqui.

O Windows roda no mesmo PC que o Fedora, então quando ele está ligado o
gateway do Fedora está desligado. A Oracle fica sempre ligada e serve
/windows/update e /windows/code-update a partir de emily-relay/data.

Uso: python3 publicar_windows_oracle.py [--so-codigo | --so-instalador]
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess

SSH_KEY = Path.home() / ".ssh/emily-oracle-ed25519"
HOST = "ubuntu@163.176.97.174"
DADOS_REMOTO = "/home/ubuntu/emily-relay/data"
LOCAL_INSTALADOR = Path.home() / ".local/share/emily/windows-updates"
LOCAL_CODIGO = Path.home() / ".local/share/emily/windows-code-updates"
_SSH_OPCOES = ["-4", "-o", "IPQoS=none", "-i", str(SSH_KEY), "-o", "BatchMode=yes",
               "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=10",
               "-o", "ServerAliveCountMax=3"]


def _sha256(caminho: Path) -> str:
    digest = hashlib.sha256()
    with caminho.open("rb") as entrada:
        for bloco in iter(lambda: entrada.read(1024 * 1024), b""):
            digest.update(bloco)
    return digest.hexdigest()


def _nome_publicado(pasta: Path, tipo: str) -> tuple[dict, Path]:
    meta = json.loads((pasta / "latest.json").read_text(encoding="utf-8"))
    if tipo == "instalador":
        arquivo = pasta / f"Emily-Setup-{meta['version']}.exe"
    else:
        arquivo = pasta / f"Emily-Code-{int(meta['version'])}.zip"
    if not arquivo.is_file() or arquivo.stat().st_size != int(meta["size"]):
        raise ValueError(f"{arquivo.name} ausente ou com tamanho diferente do manifesto")
    if _sha256(arquivo) != meta["sha256"]:
        raise ValueError(f"{arquivo.name} não confere com o SHA-256 do manifesto")
    return meta, arquivo


def _enviar(pasta: Path, subpasta: str, tipo: str, manter: int) -> dict:
    meta, arquivo = _nome_publicado(pasta, tipo)
    destino = f"{DADOS_REMOTO}/{subpasta}"
    subprocess.run(["ssh", *_SSH_OPCOES, HOST, f"mkdir -p -m 700 {destino}"],
                   check=True, timeout=60)
    temporario = f"{destino}/.upload-{arquivo.name}"
    subprocess.run(["scp", "-q", *_SSH_OPCOES, str(arquivo), f"{HOST}:{temporario}"],
                   check=True, timeout=3600)
    # Confere o hash LÁ antes de trocar o manifesto: o Windows nunca vê um
    # latest.json apontando pra arquivo incompleto.
    script = f'''
import hashlib, json, os
from pathlib import Path
pasta = Path({destino!r}); meta = {json.dumps(meta)!r}; meta = json.loads(meta)
tmp = pasta / {('.upload-' + arquivo.name)!r}; alvo = pasta / {arquivo.name!r}
d = hashlib.sha256()
with tmp.open("rb") as f:
    for b in iter(lambda: f.read(1 << 20), b""): d.update(b)
if d.hexdigest() != meta["sha256"] or tmp.stat().st_size != int(meta["size"]):
    tmp.unlink(missing_ok=True); raise SystemExit("hash diferente na Oracle")
tmp.chmod(0o600); os.replace(tmp, alvo)
m = pasta / ".latest.tmp"; m.write_text(json.dumps(meta), encoding="utf-8"); m.chmod(0o600)
os.replace(m, pasta / "latest.json")
padrao = "Emily-Setup-*.exe" if alvo.suffix == ".exe" else "Emily-Code-*.zip"
antigos = sorted((p for p in pasta.glob(padrao) if p != alvo), key=lambda p: p.stat().st_mtime)
for p in antigos[:max(0, len(antigos) - {manter - 1})]: p.unlink(missing_ok=True)
print("ok", alvo.name)
'''
    subprocess.run(["ssh", *_SSH_OPCOES, HOST, "python3 -"], input=script.encode(),
                   check=True, timeout=300)
    return meta


def publicar_instalador() -> dict:
    return _enviar(LOCAL_INSTALADOR, "windows-updates", "instalador", manter=2)


def publicar_codigo() -> dict:
    return _enviar(LOCAL_CODIGO, "windows-code-updates", "codigo", manter=3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--so-codigo", action="store_true")
    grupo.add_argument("--so-instalador", action="store_true")
    op = parser.parse_args()
    if not op.so_codigo:
        print("Oracle: instalador Windows", publicar_instalador()["version"], "publicado.")
    if not op.so_instalador:
        print("Oracle: código Windows", publicar_codigo()["version"], "publicado.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
