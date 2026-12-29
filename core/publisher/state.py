from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.config import ROOT, TIMEZONE_ES

DEFAULT_LEDGER_PATH = ROOT / "state" / "published.json"


def load_ledger(path: Path = DEFAULT_LEDGER_PATH) -> dict:
    if not path.exists():
        return {"telegram": {}, "deploys": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("telegram", {})
        data.setdefault("deploys", {})
        return data
    except Exception:
        return {"telegram": {}, "deploys": {}}


def save_ledger(data: dict, path: Path = DEFAULT_LEDGER_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def is_telegram_sent(slate_date: str, chat_id: str, path: Path = DEFAULT_LEDGER_PATH) -> bool:
    ledger = load_ledger(path)
    entries = ledger.get("telegram", {}).get(slate_date, [])
    return any(str(e.get("chat_id")) == str(chat_id) for e in entries)


def mark_telegram_sent(slate_date: str, chat_id: str, mode: str, path: Path = DEFAULT_LEDGER_PATH) -> None:
    ledger = load_ledger(path)
    entries = ledger.setdefault("telegram", {}).setdefault(slate_date, [])
    entries.append({
        "chat_id": str(chat_id),
        "mode": mode,
        "sent_at": datetime.now(ZoneInfo(TIMEZONE_ES)).isoformat(),
    })
    save_ledger(ledger, path)


def mark_deployed(slate_date: str, backend: str, project_name: str, path: Path = DEFAULT_LEDGER_PATH) -> None:
    ledger = load_ledger(path)
    ledger.setdefault("deploys", {})[slate_date] = {
        "backend": backend,
        "project": project_name,
        "deployed_at": datetime.now(ZoneInfo(TIMEZONE_ES)).isoformat(),
    }
    save_ledger(ledger, path)

def is_slot_sent(slot: str, slate_date: str, chat_id: str, path: Path = DEFAULT_LEDGER_PATH) -> bool:
    ledger = load_ledger(path)
    entries = ledger.get("slots", {}).get(slot, {}).get(slate_date, [])
    return any(str(e.get("chat_id")) == str(chat_id) for e in entries)


def mark_slot_sent(slot: str, slate_date: str, chat_id: str, mode: str, path: Path = DEFAULT_LEDGER_PATH) -> None:
    ledger = load_ledger(path)
    entries = ledger.setdefault("slots", {}).setdefault(slot, {}).setdefault(slate_date, [])
    entries.append({
        "chat_id": str(chat_id),
        "mode": mode,
        "sent_at": datetime.now(ZoneInfo(TIMEZONE_ES)).isoformat(),
    })
    save_ledger(ledger, path)
