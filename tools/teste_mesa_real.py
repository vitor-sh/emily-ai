"""Teste real (rede): o modelo usa buscar_ferramentas e o núcleo? Não executa nada.

Para cada pedido, faz até 2 chamadas: se o modelo pedir buscar_ferramentas,
a busca roda de verdade (só mexe na mesa) e a segunda chamada mostra qual
ferramenta ele escolheria. Nenhuma ferramenta do mundo é executada.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import llm  # noqa: E402
import mesa_ferramentas as mf  # noqa: E402
import modelo  # noqa: E402

PEDIDOS = [
    "liga a luz do quarto",
    "quanto espaço livre tem no meu disco? usa o terminal",
    "abre a netflix na tv",
    "baixa o video que ta aberto na aba do navegador",
    "cria um canal de texto chamado memes no servidor do discord",
    "abre uma issue no meu repo emily dizendo que o player trava",
]

for pedido in PEDIDOS:
    mesa = mf.mesa_geral(rotulo="TESTE")
    msgs = [{"role": "system", "content": modelo._system_base()},
            {"role": "user", "content": pedido}]
    escolhas = []
    t0 = time.monotonic()
    for volta in range(2):
        r = llm.chamar_com_ferramentas(msgs, mesa.esquemas(), rota_nome="conversa",
                                       max_tokens=600, stream=False)
        if not r.chamadas:
            escolhas.append("(texto) " + (r.texto or "")[:80])
            break
        c = r.chamadas[0]
        escolhas.append(f"{c.nome}({c.argumentos[:80]})")
        if c.nome != mf.NOME_BUSCA:
            break
        msgs.append({"role": "assistant", "content": r.texto or "",
                     "tool_calls": [{"id": c.id, "type": "function",
                                     "function": {"name": c.nome, "arguments": c.argumentos}}]})
        msgs.append({"role": "tool", "tool_call_id": c.id, "content": mesa.tratar(c.nome, c.args())})
    print(f"{pedido!r} [{time.monotonic() - t0:.1f}s] -> " + " | ".join(escolhas), flush=True)
