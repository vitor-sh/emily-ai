"""Teste real (rede) das fases 4 e 5: o modelo acompanha processo longo e edita arquivo.

Usa só uma pasta temporária em /tmp. Roda o laço do motor com o modelo de verdade
e executa as ferramentas de verdade (terminal na sandbox, edição no arquivo de teste).
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import laco_ferramentas  # noqa: E402
import llm  # noqa: E402
import mesa_ferramentas as mf  # noqa: E402
import modelo  # noqa: E402

pasta = Path(tempfile.mkdtemp(prefix="emily-fase45-", dir="/tmp"))
cfg = pasta / "config.ini"
cfg.write_text("[servidor]\nporta = 8080\nhost = localhost\n")

PEDIDOS = [
    f"roda no terminal: for i in 1 2 3 4 5 6 7 8 9 10; do echo passo $i; sleep 4; done; echo acabou  — e me diz quando acabar",
]

for pedido in PEDIDOS:
    mesa = mf.mesa_geral(rotulo="TESTE")
    motor = laco_ferramentas.Motor(catalogo=[], mesa=mesa, contexto_execucao={
        "dono_confirmado": True, "pedido_explicito": True, "turno_id": "t"})
    msgs = [{"role": "system", "content": modelo._system_base() + "\n\n" + modelo._INSTRUCOES_FERRAMENTAS},
            {"role": "user", "content": pedido}]
    t0, passos = time.monotonic(), []
    for volta in range(10):
        r = llm.chamar_com_ferramentas(msgs, motor.catalogo, rota_nome="conversa",
                                       max_tokens=800, stream=False)
        if not r.chamadas:
            passos.append("(texto) " + (r.texto or "")[:140].replace("\n", " "))
            break
        msgs.append(motor.mensagem_do_assistente(r.chamadas, r.texto or ""))
        ex = motor.executar(r.chamadas)
        msgs.extend(motor.mensagens(ex))
        passos += [f"{e.nome}({json.dumps(e.argumentos, ensure_ascii=False)[-90:]}) ok={e.resultado.ok}" for e in ex]
    print(f"\n>> {pedido[:70]} [{time.monotonic() - t0:.1f}s, {volta + 1} voltas]")
    for p in passos:
        print("   ", p)

print("\nconfig.ini agora:", cfg.read_text().replace("\n", " | "))
for f in pasta.glob("*"):
    f.unlink()
pasta.rmdir()
