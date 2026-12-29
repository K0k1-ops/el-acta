from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

SLOT_FILES = {
    "daily": ("reel_9x16.mp4", "Resumen diario"),
    "lupa": ("lupa_9x16.mp4", "La lupa"),
    "previa": ("previa_9x16.mp4", "La previa"),
}

SEARCH_ROOTS = [
    Path("content/nba"),
    Path("dist"),
    Path("out"),
    Path("output"),
]

MAX_VIDEO_BYTES = 49 * 1024 * 1024  # margen bajo el límite de 50 MB de Telegram Bot API


def find_video(slot: str, target_date: str) -> Path:
    filename, _ = SLOT_FILES[slot]
    matches: list[Path] = []
    for root in SEARCH_ROOTS:
        if not root.exists():
            continue
        for p in sorted(root.rglob(filename)):
            if p.is_file() and target_date in p.as_posix():
                matches.append(p)
    if not matches:
        checked = ", ".join(str(r) for r in SEARCH_ROOTS if r.exists()) or "(ninguno)"
        raise FileNotFoundError(
            f"No se encontró {filename} para {target_date} en: {checked}"
        )
    return matches[0]


def send_video(token: str, chat_id: str, video_path: Path, caption: str) -> None:
    size = video_path.stat().st_size
    if size > MAX_VIDEO_BYTES:
        raise RuntimeError(
            f"{video_path} pesa {size / (1024 * 1024):.1f} MB (límite Telegram Bot API: 50 MB)."
        )
    url = f"https://api.telegram.org/bot{token}/sendVideo"
    cmd = [
        "curl",
        "-sS",
        "-X",
        "POST",
        url,
        "-F",
        f"chat_id={chat_id}",
        "-F",
        "supports_streaming=true",
        "-F",
        f"caption={caption[:1024]}",
        "-F",
        f"video=@{video_path}",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        err = res.stderr.strip().replace(token, "***")
        raise RuntimeError(f"curl falló (exit {res.returncode}): {err}")
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        snippet = res.stdout[:200].replace(token, "***")
        raise RuntimeError(f"Respuesta no JSON de Telegram: {snippet}") from exc
    if not data.get("ok"):
        desc = str(data.get("description", data)).replace(token, "***")
        raise RuntimeError(f"Telegram sendVideo error: {desc}")


def send_text(token: str, chat_id: str, text: str) -> None:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError(f"Telegram sendMessage fallo: {str(exc).replace(token, '***')}") from exc
    if not data.get("ok"):
        desc = str(data.get("description", data)).replace(token, "***")
        raise RuntimeError(f"Telegram sendMessage error: {desc}")


def build_copy_text(slot: str, target_date: str, site_url: str) -> str:
    _, label = SLOT_FILES[slot]
    return "\n".join(
        [
            f"{label} · {target_date}",
            f"Datos y resumen: {site_url}",
            "#NBA #ElActa",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", required=True, choices=sorted(SLOT_FILES))
    parser.add_argument("--date", required=True)
    parser.add_argument("--caption-file", default="")
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()
    site_url = os.environ.get("SITE_URL", "https://el-acta.eric-mudarra.workers.dev").strip()

    if not token or not chat_id:
        raise SystemExit("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID.")

    video_path = find_video(args.slot, args.date)
    _, label = SLOT_FILES[args.slot]

    if args.caption_file and Path(args.caption_file).is_file():
        copy_text = Path(args.caption_file).read_text(encoding="utf-8").strip()
    else:
        copy_text = build_copy_text(args.slot, args.date, site_url)

    header = f"TikTok (manual) · {label} · {args.date}"
    send_video(token, chat_id, video_path, header)
    send_text(token, chat_id, copy_text)
    print(f"OK: enviado {video_path} ({video_path.stat().st_size} bytes) a Telegram privado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
