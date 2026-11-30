#!/usr/bin/env bash
# Descarga con reintentos: si se queda colgada, se corta a los 4 minutos y sigue por donde iba.
cd "$(dirname "$0")"
for m in "$@"; do
  for i in $(seq 1 12); do
    timeout 240 ollama pull "$m" >pull.txt 2>&1 && break
    sleep 3
  done
  ollama list | grep -F "$m" || { echo "NO BAJÓ $m"; tail -c 200 pull.txt; }
done
df -h /c | tail -1
