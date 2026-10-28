"""Teste ponta a ponta: pedido no chat -> modelo escolhe a_fundo -> resposta final.

Usa o laço de verdade (conversar_com_ferramentas) sem interface. Executa só a
pesquisa (somente leitura). Gasta até 12 chamadas da Brave por pedido.
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import modelo  # noqa: E402

PEDIDOS = sys.argv[1:] or [
    "Emily, faz uma pesquisa a fundo: qual foi o último resultado do Cruzeiro e quando é o próximo jogo?",
]
eventos = []


def progresso(fase, dados):
    if fase == "ferramenta":
        eventos.append(f"ferramenta {dados.get('nome')} {dados.get('args', {}).get('profundidade', '')}")
    elif fase == "etapa":
        eventos.append("etapa: " + str(dados.get("texto")))


antes = list(modelo.historico)
for pedido in PEDIDOS:
    modelo.historico.clear()
    eventos.clear()
    t0 = time.monotonic()
    resposta = modelo.conversar_com_ferramentas(pedido, canal="web", on_progresso=progresso)
    print(f"\n>> {pedido}\n   {time.monotonic() - t0:.0f}s")
    for e in eventos:
        print("   ·", e)
    print("\nRESPOSTA DA EMILY:\n" + resposta)
modelo.historico[:] = antes
