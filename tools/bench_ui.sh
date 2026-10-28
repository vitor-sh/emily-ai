#!/usr/bin/env bash
# Roda o bench da interface nas 4 combinações: GPU integrada/dedicada x com/sem efeitos.
cd "$(dirname "$0")/.."
for gpu in intel amd; do
  for modo in normal sem-efeitos; do
    arg=""; [ "$modo" = sem-efeitos ] && arg="--sem-efeitos"
    if [ "$gpu" = amd ]; then export DRI_PRIME=1; else unset DRI_PRIME; fi
    python3 tools/bench_ui.py $arg > "build-bench-$gpu-$modo.json" 2> /dev/null
    echo "== $gpu $modo"; cat "build-bench-$gpu-$modo.json"
  done
done
echo FIM
