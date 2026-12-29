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
MAX_TG_CAPTION_UTF16 = 1024
DEFAULT_SITE_URL = "https://el-acta.eric-mudarra.workers.dev"


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _truncate_utf16(text: str, limit: int) -> str:
    if _utf16_len(text) <= limit:
        return text
    budget = max(0, limit - 1)
    out: list[str] = []
    used = 0
    for ch in text:
        w = _utf16_len(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    clipped = "".join(out)
    cut = max(clipped.rfind("\n"), clipped.rfind(" "))
    if cut > len(clipped) // 2:
        clipped = clipped[:cut]
    return clipped.rstrip() + "…"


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


def _find_text_file(directory: Path, preferred_name: str) -> Path | None:
    preferred = directory / preferred_name
    if preferred.is_file():
        return preferred
    if directory.is_dir():
        candidates = sorted(p for p in directory.glob("*.txt") if p.is_file())
        if candidates:
            return candidates[0]
    return None


def build_copy_text(slot: str, target_date: str, site_url: str) -> str:
    if not os.environ.get("PUBLIC_SITE_URL", "").strip():
        os.environ["PUBLIC_SITE_URL"] = site_url

    from core.publisher.instagram import (
        build_caption_from_daily,
        build_caption_from_lupa,
        build_caption_from_previa,
    )

    if slot == "daily":
        edition_path = Path("content/nba") / target_date / "edition.json"
        if edition_path.is_file():
            return build_caption_from_daily(edition_path, target_date).strip()
    elif slot == "lupa":
        lupa_txt = _find_text_file(Path("content/nba") / target_date / "lupa", "lupa.txt")
        if lupa_txt:
            return build_caption_from_lupa(lupa_txt, target_date).strip()
    elif slot == "previa":
        previa_txt = _find_text_file(
            Path("content/nba") / "_previews" / target_date, "previa.txt"
        )
        if previa_txt:
            return build_caption_from_previa(previa_txt, target_date).strip()

    _, label = SLOT_FILES[slot]
    print(f"AVISO: sin fuente de copy para {slot}/{target_date}; usando texto básico.")
    return "\n".join(
        [
            f"{label} · {target_date}",
            f"Datos y resumen: {site_url}",
            "#NBA #ElActa",
        ]
    )


def send_document(token: str, chat_id: str, video_path: Path, caption: str) -> None:
    size = video_path.stat().st_size
    if size > MAX_VIDEO_BYTES:
        raise RuntimeError(
            f"{video_path} pesa {size / (1024 * 1024):.1f} MB (límite Telegram Bot API: 50 MB)."
        )
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    cmd = [
        "curl",
        "-sS",
        "-X",
        "POST",
        url,
        "--form-string",
        f"chat_id={chat_id}",
        "--form-string",
        "disable_content_type_detection=true",
        "--form-string",
        f"caption={_truncate_utf16(caption, MAX_TG_CAPTION_UTF16)}",
        "-F",
        f"document=@{video_path}",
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
        raise RuntimeError(f"Telegram sendDocument error: {desc}")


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
        raise RuntimeError(
            f"Telegram sendMessage fallo: {str(exc).replace(token, '***')}"
        ) from exc
    if not data.get("ok"):
        desc = str(data.get("description", data)).replace(token, "***")
        raise RuntimeError(f"Telegram sendMessage error: {desc}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", required=True, choices=sorted(SLOT_FILES))
    parser.add_argument("--date", required=True)
    parser.add_argument("--caption-file", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    site_url = (
        os.environ.get("PUBLIC_SITE_URL", "").strip()
        or os.environ.get("SITE_URL", "").strip()
        or DEFAULT_SITE_URL
    )

    video_path = find_video(args.slot, args.date)
    if args.caption_file and Path(args.caption_file).is_file():
        copy_text = Path(args.caption_file).read_text(encoding="utf-8").strip()
    else:
        copy_text = build_copy_text(args.slot, args.date, site_url)

    caption_len = _utf16_len(copy_text)
    needs_extra_msg = caption_len > MAX_TG_CAPTION_UTF16

    if args.dry_run:
        print(f"DRY-RUN archivo: {video_path} ({video_path.stat().st_size} bytes)")
        print(
            f"DRY-RUN longitud UTF-16: {caption_len} "
            f"({'2 mensajes: supera 1024' if needs_extra_msg else '1 solo mensaje'})"
        )
        print("--- CAPTION ---")
        print(copy_text)
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID.")

    send_document(token, chat_id, video_path, copy_text)
    if needs_extra_msg:
        send_text(token, chat_id, copy_text)
        print(
            f"OK: enviado documento {video_path} + copy completo aparte "
            f"({caption_len} UTF-16 > {MAX_TG_CAPTION_UTF16})."
        )
    else:
        print(
            f"OK: enviado documento {video_path} ({video_path.stat().st_size} bytes) "
            f"con descripción completa ({caption_len} UTF-16) en 1 mensaje."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
