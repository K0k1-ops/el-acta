from __future__ import annotations

import os
from pathlib import Path

from core.config import ROOT


def load_env(env_path: Path | None = None) -> dict[str, str]:
    path = env_path or (ROOT / ".env")
    loaded: dict[str, str] = {}
    if not path.exists():
        return loaded

    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if not key:
            continue
        loaded[key] = val
        os.environ.setdefault(key, val)
    return loaded
