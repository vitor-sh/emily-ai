"""Iscas SEM nomes parecidos (só sons comuns): corta falsos sem roubar "Emily" real?

Mesmo corpus do experimento_iscas.py; duração mínima do modo rápido em 0,30 s.
Uso: .venv/bin/python experimento_iscas_sons.py
"""
import glob
from pathlib import Path
import os

import numpy as np
from scipy.io import wavfile

import experimento_iscas as base
from experimento_iscas import AQUI, clipes_negativos, conversa_sintetica

GRAMATICAS = {
    "atual": ["emily", "hey emily", "[unk]"],
    "sons-curtos": ["emily", "hey emily", "[unk]", "me", "may", "mean", "many", "money"],
    "sons-todos": ["emily", "hey emily", "[unk]"] + base.ISCAS["sons"],
    "familia": ["emily", "hey emily", "[unk]", "family", "really", "enemy", "email"],
}

if __name__ == "__main__":
    neg = clipes_negativos()
    babel = {v: conversa_sintetica(neg, 8, v) for v in (3, 5)}
    reais = [wavfile.read(f)[1] for f in glob.glob(str(AQUI / "work/wake-context-private/conversation*.wav"))]
    print(f"{'gramática':14s} {'clipes':>11s} {'babel3':>7s} {'babel5':>7s} {'real':>5s}")
    for nome, g in GRAMATICAS.items():
        ok, tot = base.recall_clipes(g)
        b3 = len(base.aceitos(babel[3], g)); b5 = len(base.aceitos(babel[5], g))
        cr = sum(len(base.aceitos(x, g)) for x in reais)
        print(f"{nome:14s} {ok:4d}/{tot:<4d}{ok/tot*100:4.1f}% {b3:7d} {b5:7d} {cr:5d}", flush=True)
