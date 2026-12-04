"""Windows: cópia completa do código, sincronizada com a Oracle igual ao Fedora."""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import threading
import time

INTERVALO = 60


def fonte() -> Path:
    base = os.getenv('EMILY_FONTE_WINDOWS') or str(Path(os.getenv('LOCALAPPDATA', str(Path.home()/'AppData/Local')))/'Emily'/'fonte')
    return Path(base)


def fonte_github() -> Path:
    return fonte().with_name("fonte-github")


def disponivel() -> str | None:
    """Motivo de não sincronizar, ou None se dá."""
    if shutil.which('git') is None: return 'git não instalado'
    if not (Path.home()/'.ssh'/'emily-oracle-ed25519').is_file(): return 'chave da Oracle ausente'
    return None


def rodada() -> dict:
    motivo = disponivel()
    if motivo: return dict(ok=False, mensagem=motivo)
    import codigo_oracle
    pasta = fonte()
    if codigo_oracle.preparar_fonte(pasta):
        return dict(ok=True, recebidos=['(cópia inicial)'], enviado=False)
    return codigo_oracle.sincronizar(pasta)


def laco(dormir=time.sleep, voltas: int | None = None):
    feitas = 0
    while voltas is None or feitas < voltas:
        feitas += 1
        try:
            r = rodada()
            if r.get('conflitos'): print('[CODIGO] conflito com a Oracle: ' + ', '.join(r['conflitos']), flush=True)
        except Exception as erro:
            print('[CODIGO] sincronia adiada: ' + type(erro).__name__, flush=True)
        dormir(INTERVALO)


def iniciar_em_segundo_plano():
    if os.name != 'nt': return None
    t = threading.Thread(target=laco, name='codigo-oracle', daemon=True)
    t.start()
    return t
