from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core.config import ROOT, TIMEZONE_ES

DEFAULT_F1_LEDGER_PATH = ROOT / "state" / "f1_published.json"


def _now_es_iso() -> str:
    return datetime.now(ZoneInfo(TIMEZONE_ES)).isoformat()


def _empty_ledger() -> dict[str, Any]:
    return {"schema_version": 1, "sport": "f1", "seasons": {}}


def compute_payload_hash(event: dict[str, Any]) -> str:
    canonical = json.dumps(
        event,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def load_f1_ledger(path: Path = DEFAULT_F1_LEDGER_PATH) -> dict[str, Any]:
    if not path.exists():
        return _empty_ledger()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return _empty_ledger()
        data.setdefault("schema_version", 1)
        data.setdefault("sport", "f1")
        data.setdefault("seasons", {})
        return data
    except Exception:
        return _empty_ledger()


def save_f1_ledger(data: dict[str, Any], path: Path = DEFAULT_F1_LEDGER_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".f1_state_", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _block_slot(
    ledger: dict[str, Any],
    season: int | str,
    gp_slug: str,
    block: str,
) -> dict[str, Any]:
    return (
        ledger.setdefault("seasons", {})
        .setdefault(str(season), {})
        .setdefault(gp_slug, {})
        .setdefault("blocks", {})
        .setdefault(block, {})
    )


def get_block_record(
    season: int | str,
    gp_slug: str,
    block: str,
    path: Path = DEFAULT_F1_LEDGER_PATH,
) -> dict[str, Any] | None:
    ledger = load_f1_ledger(path)
    rec = (
        ledger.get("seasons", {})
        .get(str(season), {})
        .get(gp_slug, {})
        .get("blocks", {})
        .get(block)
    )
    return dict(rec) if isinstance(rec, dict) else None


def mark_block_generated(
    season: int | str,
    gp_slug: str,
    block: str,
    payload_hash: str,
    out_rel: str,
    has_carousel: bool,
    has_reel: bool,
    path: Path = DEFAULT_F1_LEDGER_PATH,
) -> dict[str, Any]:
    ledger = load_f1_ledger(path)
    slot = _block_slot(ledger, season, gp_slug, block)
    slot["status"] = "generated"
    slot["payload_hash"] = payload_hash
    slot["path"] = out_rel
    slot["has_carousel"] = bool(has_carousel)
    slot["has_reel"] = bool(has_reel)
    slot["revision_available"] = False
    slot["pending_hash"] = None
    slot["generated_at"] = _now_es_iso()
    slot["attempts"] = int(slot.get("attempts") or 0) + 1
    channels = slot.setdefault("channels", {})
    web = channels.setdefault("web", {})
    web["status"] = "pending"
    save_f1_ledger(ledger, path)
    return dict(slot)


def mark_block_revision(
    season: int | str,
    gp_slug: str,
    block: str,
    new_hash: str,
    path: Path = DEFAULT_F1_LEDGER_PATH,
) -> dict[str, Any]:
    ledger = load_f1_ledger(path)
    slot = _block_slot(ledger, season, gp_slug, block)
    slot["revision_available"] = True
    slot["pending_hash"] = new_hash
    slot["revision_detected_at"] = _now_es_iso()
    save_f1_ledger(ledger, path)
    return dict(slot)


def mark_channel_status(
    season: int | str,
    gp_slug: str,
    block: str,
    channel: str,
    status: str,
    url: str | None = None,
    error: str | None = None,
    path: Path = DEFAULT_F1_LEDGER_PATH,
) -> dict[str, Any]:
    ledger = load_f1_ledger(path)
    slot = _block_slot(ledger, season, gp_slug, block)
    channels = slot.setdefault("channels", {})
    ch = channels.setdefault(channel, {})
    ch["status"] = status
    ch["updated_at"] = _now_es_iso()
    if url:
        ch["url"] = url
    if error:
        ch["error"] = error
    elif "error" in ch:
        ch["error"] = None
    if channel == "web" and status == "ok":
        slot["status"] = "published"
        slot["published_at"] = _now_es_iso()
    save_f1_ledger(ledger, path)
    return dict(slot)


def main() -> int:
    parser = argparse.ArgumentParser(description="Utilidad de estado aislado para F1 (state/f1_published.json)")
    parser.add_argument("--mark-web", action="store_true", help="Marcar canal web como publicado (ok)")
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--gp", required=True, help="Slug del Gran Premio (ej. R01-australian-grand-prix)")
    parser.add_argument("--blocks", required=True, help="Bloques separados por coma")
    parser.add_argument("--url", default="", help="URL pública del GP o portada F1")
    parser.add_argument("--state-path", default="", help="Ruta alternativa opcional de ledger F1")
    args = parser.parse_args()

    state_path = Path(args.state_path) if args.state_path else DEFAULT_F1_LEDGER_PATH
    if args.mark_web:
        blocks = [b.strip().lower() for b in args.blocks.split(",") if b.strip()]
        base_url = args.url.strip().rstrip("/")
        for b in blocks:
            b_url = f"{base_url}/{b}/index.html" if base_url and base_url.endswith(args.gp) else (base_url or None)
            mark_channel_status(
                args.season,
                args.gp,
                b,
                "web",
                "ok",
                url=b_url,
                path=state_path,
            )
            print(f"[F1 STATE] web=ok -> {args.season}/{args.gp}/{b}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
