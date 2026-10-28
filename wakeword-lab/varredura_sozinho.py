"""Falsos acionamentos com UMA voz falando sozinha (frases negativas em sequência, 16 min).

Complementa varredura_limiar.py (que mede várias vozes). Mesma regra do app.
Uso: .venv/bin/python varredura_sozinho.py
"""
from experimento_iscas import clipes_negativos, conversa_sintetica
from varredura_limiar import candidatos, passa

if __name__ == "__main__":
    neg = clipes_negativos()
    solo = candidatos(conversa_sintetica(neg, 16, 1))
    print(f"{'modo':9s} {'dur':>5s} {'falsos em 16 min (1 voz)':>26s}")
    for modo, durs in (("continuo", (.30, .34, .38)), ("rapido", (.18, .24, .30, .34))):
        for dur in durs:
            print(f"{modo:9s} {dur:5.2f} {sum(passa(c, .70, dur, modo) for c in solo):26d}", flush=True)
