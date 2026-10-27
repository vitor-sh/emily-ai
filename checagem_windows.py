"""Checagem do port Windows: importa cada módulo da raiz e resume as falhas.

Roda igual no Linux, no Wine e no GitHub Actions (windows-latest):
    python checagem_windows.py [--json saida.json]

Não executa a Emily nem toca a rede. Só descobre quais módulos não carregam
no sistema atual e por quê, para guiar o port.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
import threading
import traceback
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
IGNORAR = {
    "checagem_windows", "build_emily", "build_emily_linux", "build_emily_windows",
    "pyi_rhook_emily", "main", "emily_bootstrap", "setup",
}
TEMPO_LIMITE = 20.0

def _importar(nome: str) -> tuple[str, str]:
    resultado: list[tuple[str, str]] = []

    def alvo():
        try:
            importlib.import_module(nome)
            resultado.append(("ok", ""))
        except BaseException as erro:  # noqa: BLE001 - queremos tudo, até SystemExit
            ultima = traceback.extract_tb(erro.__traceback__)[-1:]  # onde quebrou
            onde = f"{Path(ultima[0].filename).name}:{ultima[0].lineno}" if ultima else ""
            resultado.append(("falha", f"{type(erro).__name__}: {erro} [{onde}]"[:400]))

    t = threading.Thread(target=alvo, daemon=True)
    t.start()
    t.join(TEMPO_LIMITE)
    if t.is_alive():
        return "travou", f"import passou de {TEMPO_LIMITE:.0f}s"
    return resultado[0] if resultado else ("falha", "sem resultado")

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
