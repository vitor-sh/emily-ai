"""Checagem do port Windows: importa cada módulo da raiz e resume as falhas.

Roda igual no Linux, no Wine e no GitHub Actions (windows-latest):
    python checagem_windows.py [--json saida.json]

Não executa a Emily nem toca a rede. Só descobre quais módulos não carregam
no sistema atual e por quê, para guiar o port.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
IGNORAR = {
    "checagem_windows", "build_emily", "build_emily_linux", "build_emily_windows",
    "pyi_rhook_emily", "main", "emily_bootstrap", "setup",
}
TEMPO_LIMITE = 20.0
# Scripts avulsos de teste/diagnóstico que executam coisa no import (abrem
# navegador, microfone, pedem chave). Nenhum módulo da Emily os importa, então
# não contam como falha do port; aparecem só como aviso.
AVULSOS = {
    "diagnostico_whatsapp", "gravar_voz", "snowflake_proxy", "testar_ollama",
    "testepython", "validador",
}

_FILHO = r"""
import importlib, json, os, sys, traceback
from pathlib import Path
sys.path.insert(0, sys.argv[2])
try:
    importlib.import_module(sys.argv[1])
    r = ("ok", "")
except BaseException as erro:
    ultima = traceback.extract_tb(erro.__traceback__)[-1:]
    onde = f"{Path(ultima[0].filename).name}:{ultima[0].lineno}" if ultima else ""
    r = ("falha", f"{type(erro).__name__}: {erro} [{onde}]"[:400])
sys.stdout.write("\n@@CHECAGEM@@" + json.dumps(r) + "\n")
sys.stdout.flush()
os._exit(0)
"""

def _matar_arvore(proc: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _importar(nome: str) -> tuple[str, str]:
    # Um processo por módulo, com saída em arquivo e não em pipe: no Windows,
    # um neto que herda o pipe faz o subprocess.run esperar pra sempre mesmo
    # depois do timeout (o Actions ficou 20+ min preso assim).
    with tempfile.TemporaryFile() as saida, tempfile.TemporaryFile() as erros:
        proc = subprocess.Popen([sys.executable, "-c", _FILHO, nome, str(RAIZ)],
                                stdin=subprocess.DEVNULL, stdout=saida, stderr=erros,
                                cwd=str(RAIZ))
        try:
            proc.wait(timeout=TEMPO_LIMITE)
        except subprocess.TimeoutExpired:
            _matar_arvore(proc)
            return "travou", f"import passou de {TEMPO_LIMITE:.0f}s"
        saida.seek(0)
        erros.seek(0)
        stdout = saida.read().decode("utf-8", "replace")
        stderr = erros.read().decode("utf-8", "replace")
    for linha in reversed(stdout.splitlines()):
        if linha.startswith("@@CHECAGEM@@"):
            estado, detalhe = json.loads(linha[len("@@CHECAGEM@@"):])
            return estado, detalhe
    erro = stderr.strip().splitlines()[-1:] or [f"saída {proc.returncode}"]
    return "falha", f"processo morreu: {erro[0]}"[:400]

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", help="grava o resultado completo neste arquivo")
    op = parser.parse_args()
    os.environ.setdefault("EMILY_CHECAGEM", "1")
    sys.path.insert(0, str(RAIZ))
    modulos = sorted(p.stem for p in RAIZ.glob("*.py") if p.stem not in IGNORAR)
    resultado = {}
    inicio = time.monotonic()
    for i, nome in enumerate(modulos, 1):
        t0 = time.monotonic()
        estado, detalhe = _importar(nome)
        resultado[nome] = {"estado": estado, "detalhe": detalhe}
        print(f"[{i}/{len(modulos)}] {nome}: {estado} ({time.monotonic() - t0:.1f}s)",
              flush=True)
    falhas = {k: v for k, v in resultado.items()
              if v["estado"] != "ok" and k not in AVULSOS}
    avisos = {k: v for k, v in resultado.items()
              if v["estado"] != "ok" and k in AVULSOS}
    print(f"Sistema: {sys.platform} | Python {sys.version.split()[0]} | "
          f"{time.monotonic() - inicio:.0f}s")
    print(f"Módulos: {len(modulos)} | ok: {len(modulos) - len(falhas)} | falhas: {len(falhas)}")
    for nome, info in falhas.items():
        print(f"  [{info['estado']}] {nome}: {info['detalhe']}")
    for nome, info in avisos.items():
        print(f"  (script avulso) [{info['estado']}] {nome}: {info['detalhe']}")
    if op.json:
        Path(op.json).write_text(json.dumps(resultado, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
    return 1 if falhas else 0

if __name__ == "__main__":
    raise SystemExit(main())
