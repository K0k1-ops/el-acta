#!/usr/bin/env bash
set -euo pipefail
ROOT="/home/ericma/Escritorio/proyecto-deporte"
cd "$ROOT"
export PYTHONPATH="$ROOT"
exec "$ROOT/.venv/bin/python" -m core.publisher.publish --build-site --telegram "$@"
