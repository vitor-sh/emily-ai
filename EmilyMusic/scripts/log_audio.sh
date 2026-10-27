#!/usr/bin/env bash
# Grava, ao vivo, os eventos de áudio do Emily Music (decodificadores criados, falhas, player).
# Uso: bash scripts/log_audio.sh   (Ctrl-C para parar; salva em output/log-teste-loop.txt)
cd "$(dirname "$0")/.."
pid=$(adb shell pidof com.emily.music | tr -d '\r')
[ -z "$pid" ] && { echo "Abra o Emily Music no celular e rode de novo."; exit 1; }
adb logcat -c
echo "Gravando o Emily Music (pid $pid). Pode testar."
adb logcat -v time -b all --pid="$pid" \
  | grep --line-buffered -iE 'Created component|MusicPlayback|MusicAudio|ExoPlayerImpl' \
  | tee output/log-teste-loop.txt
