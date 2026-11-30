#!/usr/bin/env bash
# Los exámenes completos, uno detrás de otro y con el mismo código. Uso: todo.sh "modelo|formato|fichero" ...
export PYTHONUTF8=1
for row in "$@"; do
  IFS='|' read -r m how f <<<"$row"
  for x in $(ollama ps | tail -n +2 | awk '{print $1}'); do ollama stop "$x"; done
  .venv314/Scripts/python -W ignore experimentos/hito0/r2/examen.py "$m" "$how" >"experimentos/hito0/r2/$f.txt" 2>&1
  tail -1 "experimentos/hito0/r2/$f.txt"
done
