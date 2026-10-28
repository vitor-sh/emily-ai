#!/usr/bin/env bash
# Copia a caixa-preta da wake word do celular (via cabo/adb) para work/caixa-preta/<data>.
# Não apaga nada no celular. Rodar fora do sandbox (adb precisa do USB).
set -euo pipefail
cd "$(dirname "$0")"
destino="work/caixa-preta/$(date +%Y%m%d-%H%M)"
mkdir -p "$destino"
adb exec-out run-as com.example.emilyapp tar -cf - -C files wake-blackbox | tar -xf - -C "$destino"
echo "$(ls "$destino"/wake-blackbox/*.wav | wc -l) áudios, $(wc -l < "$destino"/wake-blackbox/eventos.jsonl) eventos em $destino"
