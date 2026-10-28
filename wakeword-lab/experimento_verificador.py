"""Segundo estágio: verificador acústico treinado em cima dos candidatos que o Vosk já aceita.

O Vosk continua achando o "emily" (recall 98% nos clipes pessoais). Cada candidato aceito vira
um vetor de 192 números do embedding de fala do openWakeWord (Google speech embedding, Apache-2.0)
e uma regressão logística decide se é chamada real. Positivos: clipes pessoais. Negativos: os
falsos que o próprio Vosk aceitou na conversa sintética (1, 3 e 5 vozes) e na conversa real.

Validação honesta: treina com alguns cômodos e mede em outro (leave-one-room-out), e os falsos
são separados por conversa (seed diferente), nunca as mesmas janelas do treino.
Uso: .venv/bin/python experimento_verificador.py
"""
import glob
import json

import numpy as np
import onnxruntime as ort
import vosk
from scipy.io import wavfile
from sklearn.linear_model import LogisticRegression

import experimento_iscas as base
from experimento_iscas import AQUI, MODELO, SR, clipes_negativos, conversa_sintetica

GRAMATICA = ["emily", "hey emily", "[unk]"]
_mel = ort.InferenceSession(str(AQUI / "work/oww/melspectrogram.onnx"))
_emb = ort.InferenceSession(str(AQUI / "work/oww/embedding_model.onnx"))
JANELA_ANTES, JANELA_DEPOIS = 1.30, 0.25   # segundos em volta do fim do nome


def candidatos(x: np.ndarray, modo: str) -> list[float]:
    """Fim (s) de cada "emily" que o app aceitaria hoje (conf>=.70, >=.34 s)."""
    rec = vosk.KaldiRecognizer(MODELO, SR, json.dumps(GRAMATICA))
    rec.SetWords(True)
    saida = []

    def tratar(res):
        p = res.get("result", [])
        if not p:
            return
        i = 1 if p[0]["word"].lower() == "hey" else 0
        if len(p) <= i or p[i]["word"].lower() != "emily":
            return
        n = p[i]
        if n["conf"] < .70 or n["end"] - n["start"] < .34:
            return
        if modo == "continuo" and (len(p) != i + 1 or len(p) > 3):
            return
        saida.append(n["end"])

    for k in range(0, len(x), 3200):
        if rec.AcceptWaveform(x[k:k + 3200].tobytes()):
            tratar(json.loads(rec.Result()))
    tratar(json.loads(rec.FinalResult()))
    return saida


def vetor(x: np.ndarray, fim: float) -> np.ndarray:
    """192 números: média e máximo dos embeddings da janela que termina logo após o nome."""
    a = int((fim - JANELA_ANTES) * SR); b = int((fim + JANELA_DEPOIS) * SR)
    seg = np.zeros(b - a, np.float32)
    lo, hi = max(0, a), min(len(x), b)
    seg[lo - a:hi - a] = x[lo:hi]
    mel = _mel.run(None, {"input": seg[None]})[0][0, 0] / 10 + 2   # (frames, 32), igual ao openWakeWord
    janelas = np.stack([mel[i:i + 76] for i in range(0, len(mel) - 75, 8)])[..., None]
    e = _emb.run(None, {"input_1": janelas.astype(np.float32)})[0][:, 0, 0]
    return np.concatenate([e.mean(0), e.max(0)])


def coletar(x: np.ndarray, modo: str) -> list[np.ndarray]:
    return [vetor(x, f) for f in candidatos(x, modo)]


if __name__ == "__main__":
    comodos = {}
    for d in sorted(glob.glob(str(AQUI.parent / "amostras_pessoas/vitor_cel_*"))):
        lista = []
        for f in sorted(glob.glob(d + "/*.wav")):
            sr, x = wavfile.read(f)
            pad = np.zeros(int(.6 * sr), np.int16)
            x = np.concatenate([pad, x, pad])
            vs = coletar(x, "rapido")
            lista.append(vs[0] if vs else None)
        if lista:
            comodos[d.rsplit("_", 1)[-1]] = lista
    neg = clipes_negativos()
    reais = [wavfile.read(f)[1] for f in glob.glob(str(AQUI / "work/wake-context-private/conversation*.wav"))]
    # Duas conversas sintéticas independentes: uma treina, outra só mede.
    base.rng = np.random.default_rng(11)
    treino_x = [conversa_sintetica(neg, 16, 1), conversa_sintetica(neg, 8, 3), conversa_sintetica(neg, 8, 5)] + reais
    base.rng = np.random.default_rng(97)
    teste_x = {"solo16": conversa_sintetica(neg, 16, 1), "babel3": conversa_sintetica(neg, 8, 3),
               "babel5": conversa_sintetica(neg, 8, 5)}
    fneg_treino = [v for x in treino_x for v in coletar(x, "rapido")]
    fneg_teste = {n: coletar(x, "rapido") for n, x in teste_x.items()}
    print(f"positivos por cômodo: { {k: sum(v is not None for v in l) for k, l in comodos.items()} }")
    print(f"falsos do Vosk p/ treino: {len(fneg_treino)} | p/ teste: { {k: len(v) for k, v in fneg_teste.items()} }",
          flush=True)

    # Leave-one-room-out: escolhe o limiar que mantém 99% dos positivos de treino.
    perdidos = tot = 0
    for sala in comodos:
        pos_tr = [v for k, l in comodos.items() if k != sala for v in l if v is not None]
        pos_te = [v for v in comodos[sala] if v is not None]
        X = np.array(pos_tr + fneg_treino); y = np.r_[np.ones(len(pos_tr)), np.zeros(len(fneg_treino))]
        clf = LogisticRegression(C=0.5, max_iter=3000, class_weight="balanced").fit(X, y)
        lim = np.quantile(clf.predict_proba(np.array(pos_tr))[:, 1], .01)
        ok = (clf.predict_proba(np.array(pos_te))[:, 1] >= lim).sum()
        perdidos += len(pos_te) - ok; tot += len(pos_te)
        fp = {n: int((clf.predict_proba(np.array(v))[:, 1] >= lim).sum()) if v else 0 for n, v in fneg_teste.items()}
        print(f"  testa em {sala:9s}: chamadas {ok}/{len(pos_te)}  falsos restantes {fp}", flush=True)
    print(f"chamadas perdidas pelo verificador (cômodo nunca visto): {perdidos}/{tot}")
