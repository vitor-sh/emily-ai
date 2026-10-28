#!/usr/bin/env bash
# Compara em qual GPU o WebKitGTK desenha: padrão vs DRI_PRIME=1 (placa dedicada).
cd "$(dirname "$0")/.."
DRI_PRIME=1 python3 tools/webkit_gpu_info.py > build-webkit-gpu-amd.txt 2>&1
for f in build-webkit-gpu.txt build-webkit-gpu-amd.txt; do
  echo "== $f"
  awk 'length($0) < 200' "$f" | grep -A1 -E '^(Type|Screen geometry|GL_RENDERER|Buffer format)' | grep -v '^--'
done
echo "== monitores ligados"
for c in /sys/class/drm/card*-*; do
  [ "$(cat "$c/status" 2>/dev/null)" = connected ] && echo "$c"
done
echo FIM
