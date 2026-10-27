"""Trava exclusiva entre processos usando um arquivo, no Linux e no Windows.

Linux usa fcntl.flock; Windows usa msvcrt.locking no primeiro byte. Em ambos
o sistema libera a trava se o processo morrer.

    with travar_arquivo(Path("algo.lock")):
        ...
"""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path
import time

@contextmanager
def travar_arquivo(caminho):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a+b") as trava:
        if os.name == "nt":
            import msvcrt
            trava.seek(0, os.SEEK_END)
            if trava.tell() == 0:
                trava.write(b"0")
                trava.flush()
            trava.seek(0)
            # LK_LOCK desiste depois de ~10 s; repetir mantém o "espera até liberar" do flock.
            while True:
                try:
                    msvcrt.locking(trava.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.1)
            try:
                yield
            finally:
                trava.seek(0)
                msvcrt.locking(trava.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(trava.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(trava.fileno(), fcntl.LOCK_UN)
