#!/usr/bin/env bash
set -uo pipefail

ROOT="/home/ericma/Escritorio/proyecto-deporte"
LOG="$ROOT/logs/daily.log"
mkdir -p "$ROOT/logs"

{
  echo "=========================================="
  echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] Inicio ejecución automática El Acta NBA"

  # Esperar red si el portátil acaba de despertar o encenderse
  for i in $(seq 1 12); do
    if getent hosts cdn.nba.com >/dev/null 2>&1; then
      break
    fi
    sleep 5
  done

  cd "$ROOT"
  if PYTHONPATH="$ROOT" "$ROOT/.venv/bin/python" sports/nba/run_daily.py; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] OK edición generada."
    if command -v notify-send >/dev/null 2>&1; then
      notify-send "El Acta · NBA lista" "Edición matinal generada. Abre content/nba/ultima/index.html" >/dev/null 2>&1 || true
    fi
  else
    echo "[$(date '+%Y-%m-%d %H:%M:%S %Z')] ERROR generando edición."
    if command -v notify-send >/dev/null 2>&1; then
      notify-send "El Acta · Error" "Revisa logs/daily.log" >/dev/null 2>&1 || true
    fi
    exit 1
  fi
} >> "$LOG" 2>&1
