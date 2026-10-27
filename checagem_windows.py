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
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
IGNORAR = {
    "checagem_windows", "build_emily", "build_emily_linux", "build_emily_windows",
    "pyi_rhook_emily", "main", "emily_bootstrap", "setup",
}
TEMPO_LIMITE = 20.0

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

def _importar(nome: str) -> tuple[str, str]:
    # Um processo por módulo: import que trava, abre janela ou deixa thread
    # presa não segura a checagem inteira (o Actions ficou 25 min preso assim).
    try:
        proc = subprocess.run([sys.executable, "-c", _FILHO, nome, str(RAIZ)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TEMPO_LIMITE, cwd=str(RAIZ))
    except subprocess.TimeoutExpired:
        return "travou", f"import passou de {TEMPO_LIMITE:.0f}s"
    for linha in reversed((proc.stdout or "").splitlines()):
        if linha.startswith("@@CHECAGEM@@"):
            estado, detalhe = json.loads(linha[len("@@CHECAGEM@@"):])
            return estado, detalhe
    erro = (proc.stderr or "").strip().splitlines()[-1:] or [f"saída {proc.returncode}"]
    return "falha", f"processo morreu: {erro[0]}"[:400]

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", help="grava o resultado completo neste arquivo")
    op = parser.parse_args()
    os.environ.setdefault("EMILY_CHECAGEM", "1")
    sys.path.insert(0, str(RAIZ))
    modulos = sorted(p.stem for p in RAIZ.glob("*.py") if p.stem not in IGNORAR)
    resultado = {}
    for nome in modulos:
        estado, detalhe = _importar(nome)
        resultado[nome] = {"estado": estado, "detalhe": detalhe}
    falhas = {k: v for k, v in resultado.items() if v["estado"] != "ok"}
    print(f"Sistema: {sys.platform} | Python {sys.version.split()[0]}")
    print(f"Módulos: {len(modulos)} | ok: {len(modulos) - len(falhas)} | falhas: {len(falhas)}")
    for nome, info in falhas.items():
        print(f"  [{info['estado']}] {nome}: {info['detalhe']}")
    if op.json:
        Path(op.json).write_text(json.dumps(resultado, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
    return 1 if falhas else 0

if __name__ == "__main__":
    raise SystemExit(main())
