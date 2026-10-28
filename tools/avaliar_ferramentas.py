"""
avaliar_ferramentas.py — o modelo de verdade escolhe a ferramenta certa?

Bateria de pedidos típicos (tools/casos_ferramentas.json) contra o modelo e o
prompt reais do chat. Para cada pedido vale a PRIMEIRA ferramenta de verdade
que o modelo pede; buscar_ferramentas é executada (só mexe na mesa) e não
conta. Nenhuma ferramenta do mundo roda: nada liga, abre ou apaga.

Uso (precisa de rede, então pelo Terminal):
    python3 tools/avaliar_ferramentas.py            # todos os casos
    python3 tools/avaliar_ferramentas.py luz tv     # só os que contêm essas palavras

Grava o resultado em tools/avaliacoes/AAAA-MM-DD_HHMM.json e compara com a
rodada anterior, para ver na hora se uma mudança de prompt ou de modelo piorou.
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

import llm  # noqa: E402
import mesa_ferramentas as mf  # noqa: E402
import modelo  # noqa: E402

CASOS = Path(__file__).with_name("casos_ferramentas.json")
PASTA = Path(__file__).with_name("avaliacoes")
VOLTAS = 3
PARALELO = 4


def _system() -> str:
    try:
        return modelo._mensagens_para_turno("")[0]["content"]
    except Exception:  # noqa: BLE001 - sem memória/perfil, o prompt base basta
        return modelo._system_base() + "\n\n" + modelo._INSTRUCOES_FERRAMENTAS


def avaliar(caso: dict, system: str) -> dict:
    mesa = mf.mesa_geral(rotulo="AVAL")
    msgs = [{"role": "system", "content": system},
            {"role": "user", "content": caso["pedido"]}]
    escolhida, buscas, t0 = "nenhuma", [], time.monotonic()
    erro = ""
    try:
        for _ in range(VOLTAS):
            catalogo = modelo._catalogo_com_comentario(mesa.esquemas())
            r = llm.chamar_com_ferramentas(msgs, catalogo, rota_nome="conversa",
                                           max_tokens=600, stream=False)
            if not r.chamadas:
                break
            c = r.chamadas[0]
            if c.nome not in mf.ESCALONADORES:
                escolhida = c.nome
                break
            args = {k: v for k, v in c.args().items() if k != "comentario_progresso"}
            buscas.append(args.get("consulta") or args.get("dominio") or "")
            msgs.append({"role": "assistant", "content": r.texto or "", "tool_calls": [
                {"id": c.id, "type": "function",
                 "function": {"name": c.nome, "arguments": json.dumps(args, ensure_ascii=False)}}]})
            msgs.append({"role": "tool", "tool_call_id": c.id, "content": mesa.tratar(c.nome, args)})
    except Exception as e:  # noqa: BLE001 - erro de rede/modelo vira falha do caso
        erro = f"{type(e).__name__}: {str(e)[:120]}"
    return {"pedido": caso["pedido"], "aceitas": caso["aceitas"], "escolhida": escolhida,
            "ok": not erro and escolhida in caso["aceitas"], "buscas": buscas,
            "segundos": round(time.monotonic() - t0, 1), "erro": erro}


def _anterior():
    if not PASTA.is_dir():
        return {}
    arquivos = sorted(PASTA.glob("*.json"))
    if not arquivos:
        return {}
    try:
        dados = json.loads(arquivos[-1].read_text(encoding="utf-8"))
        return {r["pedido"]: r for r in dados.get("resultados", [])}
    except (OSError, ValueError):
        return {}


def main(filtros) -> int:
    casos = json.loads(CASOS.read_text(encoding="utf-8"))["casos"]
    if filtros:
        casos = [c for c in casos if any(f.lower() in c["pedido"].lower() for f in filtros)]
    system = _system()
    anterior = _anterior()
    print(f"Avaliando {len(casos)} pedidos com {llm.rota('conversa').modelo}...\n", flush=True)
    with ThreadPoolExecutor(PARALELO) as pool:
        resultados = list(pool.map(lambda c: avaliar(c, system), casos))
    for r in resultados:
        antes = anterior.get(r["pedido"])
        mudou = ""
        if antes and antes["ok"] != r["ok"]:
            mudou = "  <- PIOROU" if antes["ok"] else "  <- melhorou"
        marca = "ok " if r["ok"] else "ERR"
        busca = f" (buscou: {', '.join(b for b in r['buscas'] if b)})" if r["buscas"] else ""
        detalhe = r["erro"] or r["escolhida"]
        print(f"[{marca}] {r['pedido'][:58]:58} -> {detalhe}{busca} [{r['segundos']}s]{mudou}")
    acertos = sum(r["ok"] for r in resultados)
    com_busca = sum(bool(r["buscas"]) for r in resultados)
    tempo = sum(r["segundos"] for r in resultados) / max(1, len(resultados))
    print(f"\nAcertos: {acertos}/{len(resultados)} ({100 * acertos // max(1, len(resultados))}%) · "
          f"usaram busca: {com_busca} · tempo médio: {tempo:.1f}s")
    if not filtros:
        PASTA.mkdir(exist_ok=True)
        saida = PASTA / f"{datetime.now():%Y-%m-%d_%H%M}.json"
        saida.write_text(json.dumps({"modelo": llm.rota("conversa").modelo,
                                     "acertos": acertos, "total": len(resultados),
                                     "resultados": resultados}, ensure_ascii=False, indent=2),
                         encoding="utf-8")
        print(f"Resultado salvo em {saida.relative_to(RAIZ)}")
    return 0 if acertos == len(resultados) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
