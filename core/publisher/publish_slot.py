from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import requests

from core.config import CONTENT_DIR
from core.env import load_env
from core.publisher.state import is_slot_sent, mark_slot_sent

TG_API_BASE = "https://api.telegram.org/bot{token}/{method}"


def _sanitize(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def _mask_chat(chat_id: str) -> str:
    s = str(chat_id or "")
    if len(s) <= 4:
        return "***"
    return f"{s[:3]}***{s[-2:]}"


def _build_keyboard(slot: str, slate_date: str, public_url: str) -> dict | None:
    base = (public_url or "").strip().rstrip("/")
    if not base:
        return None
    if slot == "lupa":
        return {
            "inline_keyboard": [
                [{"text": "Ver La lupa en la web", "url": f"{base}/nba/{slate_date}/lupa/index.html"}],
                [
                    {"text": "Briefing completo", "url": f"{base}/nba/{slate_date}/index.html"},
                    {"text": "Carrusel 4:5", "url": f"{base}/nba/{slate_date}/social/index.html"},
                ],
                [{"text": "Portada y archivo", "url": f"{base}/"}],
            ]
        }
    return {
        "inline_keyboard": [
            [{"text": "Ver La previa en la web", "url": f"{base}/nba/previa/{slate_date}/index.html"}],
            [{"text": "Portada y archivo", "url": f"{base}/"}],
        ]
    }


def _send_photo(token: str, chat_id: str, photo_path: Path, caption: str, keyboard: dict | None) -> None:
    data: dict = {"chat_id": str(chat_id), "caption": caption[:1024]}
    if keyboard:
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    url = TG_API_BASE.format(token=token, method="sendPhoto")
    with photo_path.open("rb") as fh:
        try:
            r = requests.post(
                url,
                data=data,
                files={"photo": (photo_path.name, fh, "image/png")},
                timeout=40,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Error de red en sendPhoto: {_sanitize(str(exc), token)}") from None
    body = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
    if r.status_code != 200 or not body.get("ok"):
        desc = body.get("description") or f"HTTP {r.status_code}"
        raise RuntimeError(f"Telegram rechazó sendPhoto: {_sanitize(str(desc), token)}")


def _send_video(token: str, chat_id: str, video_path: Path, caption: str) -> None:
    url = TG_API_BASE.format(token=token, method="sendVideo")
    data = {
        "chat_id": str(chat_id),
        "caption": caption[:1024],
        "supports_streaming": "true",
        "width": "1080",
        "height": "1920",
    }
    with video_path.open("rb") as fh:
        try:
            r = requests.post(
                url,
                data=data,
                files={"video": (video_path.name, fh, "video/mp4")},
                timeout=120,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Error de red en sendVideo: {_sanitize(str(exc), token)}") from None
    body = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
    if r.status_code != 200 or not body.get("ok"):
        desc = body.get("description") or f"HTTP {r.status_code}"
        raise RuntimeError(f"Telegram rechazó sendVideo: {_sanitize(str(desc), token)}")


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Publicar La lupa (+ vídeo 9:16) o La previa en Telegram.")
    parser.add_argument("--slot", choices=["lupa", "previa"], required=True)
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD")
    parser.add_argument("--video", action="store_true", help="Adjuntar reel_9x16.mp4 (solo slot lupa)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    public_url = os.environ.get("PUBLIC_SITE_URL", "").strip()

    if args.slot == "lupa":
        slot_dir = CONTENT_DIR / "nba" / args.date / "lupa"
        card_path = slot_dir / "lupa_card.png"
        text_path = slot_dir / "lupa.txt"
        video_path = CONTENT_DIR / "nba" / args.date / "social" / "reel_9x16.mp4"
    else:
        slot_dir = CONTENT_DIR / "nba" / "_previews" / args.date
        card_path = slot_dir / "previa_card.png"
        text_path = slot_dir / "previa.txt"
        video_path = None

    qa_path = slot_dir / "qa_report.json"
    if not qa_path.exists():
        print(f"[ERROR] Falta {qa_path}")
        return 1
    qa = json.loads(qa_path.read_text(encoding="utf-8"))
    if args.slot == "previa" and qa.get("has_games") is False:
        print(f"[OMITIDO] Sin partidos programados para {args.date}.")
        return 0
    if qa.get("all_passed") is not True:
        print(f"[ERROR] QA no superado para {args.slot} {args.date}.")
        return 1
    if not card_path.exists() or not text_path.exists():
        print(f"[ERROR] Faltan {card_path} o {text_path}.")
        return 1

    caption = text_path.read_text(encoding="utf-8").strip()
    keyboard = _build_keyboard(args.slot, args.date, public_url)
    use_video = bool(args.slot == "lupa" and args.video and video_path and video_path.exists())
    if args.slot == "lupa" and args.video and not use_video:
        raise FileNotFoundError(f"Se pidió --video pero falta {video_path}")

    already = is_slot_sent(args.slot, args.date, chat_id) if chat_id else False
    if already and not args.force and not args.dry_run:
        print(f"[OMITIDO] {args.slot} {args.date} ya fue enviado a {_mask_chat(chat_id)} (usa --force para repetir).")
        return 0

    print(f"=== El Acta · Slot '{args.slot}' · Fecha {args.date} ===")
    print(f"  Tarjeta: {card_path.name} ({card_path.stat().st_size // 1024} KB)")
    print(f"  Texto: {len(caption)} chars | Botones: {len(keyboard['inline_keyboard']) if keyboard else 0} fila(s)")
    if use_video and video_path:
        print(f"  Vídeo 9:16: {video_path.name} ({video_path.stat().st_size / (1024 * 1024):.2f} MB)")

    if args.dry_run:
        print("  [DRY-RUN] Sin envío real.")
        return 0
    if not token or not chat_id:
        print("[ERROR] Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
        return 1

    _send_photo(token, chat_id, card_path, caption, keyboard)
    sent_mode = "card+buttons" if keyboard else "card"
    if use_video and video_path:
        d_parts = args.date.split("-")
        d_es = f"{d_parts[2]}/{d_parts[1]}/{d_parts[0]}" if len(d_parts) == 3 else args.date
        _send_video(token, chat_id, video_path, f"El Acta · NBA · Resumen 9:16 · Jornada {d_es}")
        sent_mode += "+video"

    mark_slot_sent(args.slot, args.date, chat_id, sent_mode)
    print(f"  OK enviado ({sent_mode}) a {_mask_chat(chat_id)} y registrado en state/published.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
