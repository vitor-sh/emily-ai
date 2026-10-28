#!/usr/bin/env bash
# Antes x depois intercalados (A B A B A B), para o ruído da máquina pesar igual nos dois.
# Uso: bash tools/bench_ab.sh <pasta_web_antiga>
cd "$(dirname "$0")/.."
antigo="$1"
for i in 1 2 3; do
  for lado in antes depois; do
    if [ "$lado" = antes ]; then export EMILY_WEB="$antigo"; else unset EMILY_WEB; fi
    python3 tools/bench_ui.py > "build-ab-$lado-$i.json" 2> /dev/null
  done
done
python3 - <<'E'
import json, statistics as st
for lado in ("antes", "depois"):
    rs = [json.load(open(f"build-ab-{lado}-{i}.json")) for i in (1, 2, 3)]
    est = {t: st.median(r["estavel"][t][1] for r in rs) for t in rs[0]["estavel"]}
    prim = {t: st.median(r["trocas_ms"][k][1] for r in rs) for k, t in enumerate(["config", "inicio", "code"])}
    fps = st.median(r["ocioso_fim"]["fps"] for r in rs)
    print(f"{lado:6s} estável (até 2º quadro, ms): {est}  1ª vez: {prim}  fps ocioso: {fps}")
E
echo FIM
