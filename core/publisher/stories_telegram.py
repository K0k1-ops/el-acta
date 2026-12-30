from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from core.config import CONTENT_DIR
from core.publisher.tiktok_telegram import _run_tg_curl, send_document


def _stories_dir(slot: str, target_date: str) -> Path:
    return {
        "daily": CONTENT_DIR / "nba" / target_date / "social" / "stories",
        "previa": CONTENT_DIR / "nba" / "_previews" / target_date / "stories",
        "parte": CONTENT_DIR / "nba" / "_parte" / target_date / "stories",
        "oficial": CONTENT_DIR / "nba" / "_oficial" / target_date / "stories",
    }[slot]


def send_photo(token: str, chat_id: str, file_path: Path, caption: str = "") -> None:
    url = f"https://api.telegram.org/bot{token}/sendPhoto"
    cmd = ["curl", "-sS", "-X", "POST", url, "--form-string", f"chat_id={chat_id}"]
    if caption:
        cmd.extend(["--form-string", f"caption={caption[:1000]}"])
    cmd.extend(["-F", f"photo=@{file_path};filename={file_path.name}"])
    _run_tg_curl(cmd, token, "sendPhoto")


def main() -> int:
    ap = argparse.ArgumentParser(description="Envía Historias IG 9:16 al canal privado de Telegram.")
    ap.add_argument("--slot", required=True, choices=("daily", "previa", "parte", "oficial"))
    ap.add_argument("--date", required=True)
    ap.add_argument("--delivery", choices=("photo", "document", "both"), default="photo")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    sdir = _stories_dir(args.slot, args.date)
    manifest = sdir / "manifest.json"
    if not manifest.is_file():
        print(f"ERROR: falta {manifest} (ejecuta primero python -m core.renderer.stories_9x16 --slot {args.slot} --date {args.date})", file=sys.stderr)
        return 1

    data = json.loads(manifest.read_text(encoding="utf-8"))
    stories = data.get("stories") or []
    base_url = (os.environ.get("PUBLIC_SITE_URL") or "https://el-acta.eric-mudarra.workers.dev").strip().rstrip("/")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()

    for idx, st in enumerate(stories, 1):
        fp = sdir / st["file"]
        if not fp.is_file():
            continue
        link = f"{base_url}{st['link_path']}" if st.get("link_path") else base_url
        cap = "\n".join([
            f"HISTORIA IG ({idx}/{len(stories)}) · {args.slot.upper()} · {args.date}",
            st.get("title", ""),
            f"Sticker: {st.get('sticker', '')}",
            f"Enlace: {link}",
        ])
        if args.dry_run:
            print(f"[DRY-RUN {args.delivery}] {fp} ({fp.stat().st_size // 1024} KB)\n{cap}\n---")
            continue
        if not token or not chat_id:
            print("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID", file=sys.stderr)
            return 2
        if args.delivery in ("photo", "both"):
            send_photo(token, chat_id, fp, cap)
        if args.delivery in ("document", "both"):
            send_document(token, chat_id, fp, cap if args.delivery == "document" else "")
        print(f"OK Telegram ({args.delivery}): {fp.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
