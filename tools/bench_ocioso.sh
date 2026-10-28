#!/usr/bin/env bash
# CPU gasta pela interface PARADA na tela inicial (o que pesa no fundo enquanto você usa o PC).
# Mede o WebKitWebProcess do bench durante 20 s, depois de 5 s de aquecimento.
# Uso: bash tools/bench_ocioso.sh [pasta_web_antiga]
cd "$(dirname "$0")/.."
medir() {
  python3 tools/bench_ui.py --ocioso 30 $2 > /dev/null 2>&1 &
  local bench=$!
  sleep 5
  local wp
  wp=$(pgrep -P "$bench" -f WebKitWebProcess | head -1)
  [ -z "$wp" ] && wp=$(pgrep -n -f WebKitWebProcess)
  local t0 t1
  t0=$(awk '{print $14+$15}' "/proc/$wp/stat"); sleep 20; t1=$(awk '{print $14+$15}' "/proc/$wp/stat")
  echo "$1: $(( (t1 - t0) * 100 / 100 / 20 ))% de um núcleo (WebKit, tela inicial parada)"
  wait "$bench"
}
if [ -n "$1" ]; then EMILY_WEB="$1" medir antes; fi
unset EMILY_WEB; medir depois
medir "sem animações infinitas/blur" --sem-efeitos
echo FIM
