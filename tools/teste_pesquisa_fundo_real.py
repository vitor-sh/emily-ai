"""Teste real da pesquisa a fundo (rede + modelo). Gasta até 12 chamadas da Brave por pergunta.

Uso: python3 tools/teste_pesquisa_fundo_real.py ["pergunta"]
Salva o relatório completo em tools/avaliacoes/fundo_<hora>.txt.
"""
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
import pesquisa  # noqa: E402
import pesquisa_a_fundo  # noqa: E402

PERGUNTAS = sys.argv[1:] or [
    "Quanto custa a RTX 5090 no Brasil hoje e vale a pena comparada à RTX 5080?",
    "Qual foi o último resultado do Cruzeiro e quando é o próximo jogo?",
    "O que é o Genshin Impact 'Where Mercy Endures' e quando saiu?",
]
pasta = RAIZ / "tools" / "avaliacoes"
pasta.mkdir(exist_ok=True)
antes = pesquisa.uso_brave()["chamadas"]
for pergunta in PERGUNTAS:
    t0 = time.monotonic()
    texto = pesquisa_a_fundo.pesquisar_a_fundo(pergunta, progresso=lambda e: print("   ·", e, flush=True))
    dt = time.monotonic() - t0
    arquivo = pasta / f"fundo_{time.strftime('%H%M%S')}.txt"
    arquivo.write_text(texto, encoding="utf-8")
    cob = re.search(r"Cobertura: ([^\n]+)", texto)
    desc = re.search(r"descartadas por não baterem com a página: (\d+)", texto)
    print(f"\n>> {pergunta}\n   {dt:.0f}s · {cob.group(1) if cob else '?'}")
    print(f"   descartadas: {desc.group(1) if desc else '?'} · relatório: {arquivo.relative_to(RAIZ)}")
    for linha in texto.splitlines():
        if linha.startswith(("### ", "- ", "  confiança", "SEM RESPOSTA", "DIVERGÊNCIAS")):
            print("   " + linha[:170])
    print()
print(f"Chamadas da Brave: {pesquisa.uso_brave()['chamadas'] - antes}")
