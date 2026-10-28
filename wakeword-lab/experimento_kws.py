"""Compara a wake word atual (Vosk + regra do app) com o keyword spotter do sherpa-onnx.

O sherpa-onnx KWS é um transdutor zipformer streaming de 3,3 MB treinado SÓ para achar
palavras-chave (open vocabulary), ao contrário do Vosk, que é ASR genérico com gramática.
Também mede a fusão: Vosk aceita E o KWS disparou perto (±1,2 s).

Recall: 610 clipes pessoais. Falsos: conversa sintética de 1, 3 e 5 vozes + conversa real.
Uso: .venv/bin/python experimento_kws.py
"""
import glob
import json
from pathlib import Path

import numpy as np
import sentencepiece as spm
import sherpa_onnx
import vosk
from scipy.io import wavfile

from experimento_iscas import AQUI, MODELO, SR, clipes_negativos, conversa_sintetica

KWS_DIR = AQUI / "work/kws/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
GRAMATICA = ["emily", "hey emily", "[unk]"]
_bpe = spm.SentencePieceProcessor(model_file=str(KWS_DIR / "bpe.model"))


def tokens_de(frase: str) -> str:
    return " ".join(_bpe.encode(frase.upper(), out_type=str))


def criar_kws(limiar: float, boost: float, frases=("EMILY", "HEY EMILY")) -> sherpa_onnx.KeywordSpotter:
    arq = AQUI / "work/kws/keywords_emily.txt"
    arq.write_text("".join(f"{tokens_de(f)} @{f.replace(' ', '_')}\n" for f in frases))
    return sherpa_onnx.KeywordSpotter(
        tokens=str(KWS_DIR / "tokens.txt"),
        encoder=str(KWS_DIR / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        decoder=str(KWS_DIR / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        joiner=str(KWS_DIR / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
        keywords_file=str(arq), num_threads=2, keywords_score=boost,
        keywords_threshold=limiar, num_trailing_blanks=1, provider="cpu",
    )


def disparos_kws(kws, x: np.ndarray) -> list[float]:
    """Instantes (s) em que o KWS disparou, alimentando blocos de 100 ms como no app."""
    s = kws.create_stream()
    y = x.astype(np.float32) / 32768
    saida = []
    for k in range(0, len(y), 1600):
        s.accept_waveform(SR, y[k:k + 1600])
        while kws.is_ready(s):
            kws.decode_stream(s)
            if kws.get_result(s):
                saida.append((k + 1600) / SR)
                kws.reset_stream(s)
    s.accept_waveform(SR, np.zeros(int(.6 * SR), np.float32))
    s.input_finished()
    while kws.is_ready(s):
        kws.decode_stream(s)
        if kws.get_result(s):
            saida.append(len(y) / SR)
            kws.reset_stream(s)
    return saida


def aceitos_vosk(x: np.ndarray, modo: str, dur_min: float = .34) -> list[float]:
    """Mesma regra do WakeWordCandidateEvaluator: conf>=.70, duração mínima, posição."""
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
        if n["conf"] < .70 or n["end"] - n["start"] < dur_min:
            return
        if modo == "continuo" and (len(p) != i + 1 or len(p) > 3):
            return
        saida.append(n["end"])

    for k in range(0, len(x), 3200):
        if rec.AcceptWaveform(x[k:k + 3200].tobytes()):
            tratar(json.loads(rec.Result()))
    tratar(json.loads(rec.FinalResult()))
    return saida


def fusao(v: list[float], k: list[float], janela: float = 1.2) -> int:
    return sum(any(abs(a - b) <= janela for b in k) for a in v)


if __name__ == "__main__":
    clipes = []
    for d in sorted(glob.glob(str(AQUI.parent / "amostras_pessoas/vitor_cel_*"))):
        for f in sorted(glob.glob(d + "/*.wav")):
            sr, x = wavfile.read(f)
            if x.ndim > 1:
                x = x[:, 0]
            pad = np.zeros(int(.6 * sr), np.int16)
            clipes.append(np.concatenate([pad, x.astype(np.int16), pad]))
    neg = clipes_negativos()
    longos = {"solo16": conversa_sintetica(neg, 16, 1), "babel3": conversa_sintetica(neg, 8, 3),
              "babel5": conversa_sintetica(neg, 8, 5)}
    reais = [wavfile.read(f)[1] for f in glob.glob(str(AQUI / "work/wake-context-private/conversation*.wav"))]
    longos["real"] = np.concatenate(reais) if reais else np.zeros(SR, np.int16)
    minutos = sum(len(x) for x in longos.values()) / SR / 60
    print(f"recall: {len(clipes)} clipes | falsos: {minutos:.0f} min de conversa", flush=True)

    vosk_c = [aceitos_vosk(x, "continuo") for x in clipes]
    vosk_r = [aceitos_vosk(x, "rapido") for x in clipes]
    vosk_fp = {n: (aceitos_vosk(x, "continuo"), aceitos_vosk(x, "rapido")) for n, x in longos.items()}
    print(f"{'detector':34s} {'recall':>13s} " + " ".join(f"{n:>7s}" for n in longos))
    print(f"{'vosk atual contínuo':34s} {sum(map(bool, vosk_c)):4d}/{len(clipes)} "
          f"{sum(map(bool, vosk_c))/len(clipes)*100:5.1f}% " + " ".join(f"{len(v[0]):7d}" for v in vosk_fp.values()))
    print(f"{'vosk atual rápido':34s} {sum(map(bool, vosk_r)):4d}/{len(clipes)} "
          f"{sum(map(bool, vosk_r))/len(clipes)*100:5.1f}% " + " ".join(f"{len(v[1]):7d}" for v in vosk_fp.values()), flush=True)

    for limiar in (.15, .20, .25, .30, .35):
        for boost in (1.0, 2.0):
            kws = criar_kws(limiar, boost)
            k_cl = [disparos_kws(kws, x) for x in clipes]
            k_fp = {n: disparos_kws(kws, x) for n, x in longos.items()}
            ok = sum(map(bool, k_cl))
            print(f"{f'kws th={limiar:.2f} boost={boost:.1f}':34s} {ok:4d}/{len(clipes)} {ok/len(clipes)*100:5.1f}% "
                  + " ".join(f"{len(v):7d}" for v in k_fp.values()), flush=True)
            for modo, vc, idx in (("contínuo", vosk_c, 0), ("rápido", vosk_r, 1)):
                ok = sum(fusao(v, k) > 0 for v, k in zip(vc, k_cl))
                print(f"{f'  vosk {modo} + kws':34s} {ok:4d}/{len(clipes)} {ok/len(clipes)*100:5.1f}% "
                      + " ".join(f"{fusao(vosk_fp[n][idx], k_fp[n]):7d}" for n in longos), flush=True)
