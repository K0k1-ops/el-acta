from __future__ import annotations

import json
import os
from contextlib import ExitStack
from pathlib import Path

import requests

from core.config import BRAND_NAME
from core.publisher.state import is_telegram_sent, mark_telegram_sent
from core.publisher.tg_card import _fecha_es, _pct_es, _pm_es, render_tg_card

TG_API_BASE = "https://api.telegram.org/bot{token}/{method}"
TG_CAPTION_LIMIT = 1024
TG_MESSAGE_LIMIT = 4096
TG_ALBUM_MAX = 10


def _sanitize(text: str, token: str) -> str:
    if not token:
        return text
    return text.replace(token, "<TOKEN_OCULTO>")


def _mask_chat_id(chat_id: str) -> str:
    s = str(chat_id)
    if s.startswith("@"):
        return s
    if len(s) <= 5:
        return "***"
    return f"{s[:3]}***{s[-2:]}"


def build_selector_keyboard(public_url: str, slate_date: str, has_social: bool = True) -> dict | None:
    base = public_url.strip().rstrip("/")
    if not base.startswith(("https://", "http://")):
        return None
    row1 = [{"text": "Leer briefing completo", "url": f"{base}/nba/{slate_date}/index.html"}]
    if has_social:
        row1.append({"text": "Ver carrusel 4:5", "url": f"{base}/nba/{slate_date}/social/index.html"})
    row2 = [{"text": "Portada y archivo", "url": f"{base}/"}]
    return {"inline_keyboard": [row1, row2]}


def _build_card_caption(edition: dict) -> str:
    slate_date = str(edition.get("slate_date") or "")
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    lines = [
        f"{BRAND_NAME} · NBA · {_fecha_es(slate_date)}",
        f"{len(games)} partidos analizados.",
    ]
    if mvp:
        lines.append(
            f"MVP ganador: {mvp['name']} ({mvp['team']}) · "
            f"{mvp['pts']} PTS · {mvp['reb']} REB · {mvp['ast']} AST · "
            f"{_pct_es(mvp.get('fg_pct', 0))} TC · 3P {mvp.get('tp', '0/0')} · {_pm_es(mvp.get('plus_minus', 0))}"
        )
    lines.append("Elige debajo si quieres ver el briefing completo, el carrusel 4:5 o el archivo.")
    return "\n".join(lines)[:TG_CAPTION_LIMIT]


def check_qa_gate(edition_dir: Path) -> dict:
    qa_path = edition_dir / "editorial" / "qa_report.json"
    if not qa_path.exists():
        raise RuntimeError(f"Bloqueado: falta {qa_path}. Ejecuta antes run_daily.py.")
    qa = json.loads(qa_path.read_text(encoding="utf-8"))
    if not qa.get("all_passed"):
        raise RuntimeError(f"Bloqueado por QA gate: {qa_path} no está en verde (all_passed=false).")
    return qa


def split_message(text: str, limit: int = TG_MESSAGE_LIMIT) -> list[str]:
    clean = text.strip()
    if len(clean) <= limit:
        return [clean] if clean else []
    chunks: list[str] = []
    cur = ""
    for line in clean.splitlines():
        cand = f"{cur}\n{line}" if cur else line
        if len(cand) <= limit:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]
            cur = line
    if cur:
        chunks.append(cur)
    return chunks


def _post_json(token: str, method: str, payload: dict, timeout: int = 30) -> dict:
    url = TG_API_BASE.format(token=token, method=method)
    try:
        r = requests.post(url, json=payload, timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"Error de red con Telegram ({method}): {_sanitize(str(exc), token)}") from None
    try:
        body = r.json()
    except Exception:
        body = {}
    if r.status_code != 200 or not body.get("ok"):
        desc = body.get("description") or f"HTTP {r.status_code}"
        raise RuntimeError(f"Telegram rechazó {method}: {_sanitize(str(desc), token)}")
    return body


def verify_bot(token: str) -> dict:
    url = TG_API_BASE.format(token=token, method="getMe")
    try:
        r = requests.get(url, timeout=15)
    except requests.RequestException as exc:
        raise RuntimeError(f"Error de red en getMe: {_sanitize(str(exc), token)}") from None
    try:
        body = r.json()
    except Exception:
        body = {}
    if r.status_code != 200 or not body.get("ok"):
        desc = body.get("description") or f"HTTP {r.status_code}"
        raise RuntimeError(f"Token inválido o rechazado: {_sanitize(str(desc), token)}")
    return body.get("result") or {}


def send_edition_to_telegram(
    edition_dir: Path,
    token: str,
    chat_id: str,
    send_carousel: bool = True,
    public_url: str = "",
    dry_run: bool = False,
    force: bool = False,
    ledger_path: Path | None = None,
    mode_override: str = "",
) -> dict:
    check_qa_gate(edition_dir)

    edition = json.loads((edition_dir / "edition.json").read_text(encoding="utf-8"))
    slate_date = str(edition.get("slate_date") or edition_dir.name)
    social_dir = edition_dir / "social"
    has_social_html = (social_dir / "index.html").exists()

    keyboard = build_selector_keyboard(public_url, slate_date, has_social=has_social_html) if public_url.strip() else None
    button_labels = [btn["text"] for row in keyboard["inline_keyboard"] for btn in row] if keyboard else []

    raw_mode = (mode_override or os.environ.get("TELEGRAM_MODE", "")).strip().lower()
    if raw_mode not in ("card", "buttons", "album", "text"):
        if keyboard and not send_carousel:
            raw_mode = "card"
        elif send_carousel:
            raw_mode = "album"
        else:
            raw_mode = "buttons" if keyboard else "text"

    if ledger_path is not None:
        already = is_telegram_sent(slate_date, chat_id, path=ledger_path) if chat_id else False
    else:
        already = is_telegram_sent(slate_date, chat_id) if chat_id else False

    if already and not force and not dry_run:
        return {
            "status": "skipped_duplicate",
            "slate_date": slate_date,
            "chat_masked": _mask_chat_id(chat_id),
        }

    # --- MODO CARD: 1 tarjeta PNG crema + pie corto + botones reales debajo ---
    if raw_mode == "card":
        card_path = social_dir / "tg_card.png"
        render_tg_card(edition, card_path)
        caption = _build_card_caption(edition)
        plan = {
            "slate_date": slate_date,
            "chat_masked": _mask_chat_id(chat_id) if chat_id else "(sin configurar)",
            "slides": [card_path.name],
            "album_batches": 0,
            "total_kb": card_path.stat().st_size // 1024,
            "text_chars": len(caption),
            "caption_in_album": True,
            "followup_messages": 0,
            "buttons": button_labels,
            "tg_mode": "card",
            "already_sent": already,
        }
        if dry_run:
            plan["status"] = "dry_run"
            return plan
        if not token or not chat_id:
            raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env.")

        data_payload: dict = {"chat_id": str(chat_id), "caption": caption}
        if keyboard:
            data_payload["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
        url = TG_API_BASE.format(token=token, method="sendPhoto")
        with card_path.open("rb") as fh:
            try:
                r = requests.post(
                    url,
                    data=data_payload,
                    files={"photo": (card_path.name, fh, "image/png")},
                    timeout=30,
                )
            except requests.RequestException as exc:
                raise RuntimeError(f"Error de red enviando tarjeta: {_sanitize(str(exc), token)}") from None
        try:
            body = r.json()
        except Exception:
            body = {}
        if r.status_code != 200 or not body.get("ok"):
            desc = body.get("description") or f"HTTP {r.status_code}"
            raise RuntimeError(f"Telegram rechazó sendPhoto: {_sanitize(str(desc), token)}")

        sent_mode = "card+buttons" if keyboard else "card"
        if ledger_path is not None:
            mark_telegram_sent(slate_date, chat_id, sent_mode, path=ledger_path)
        else:
            mark_telegram_sent(slate_date, chat_id, sent_mode)
        plan["status"] = "sent"
        plan["mode"] = sent_mode
        return plan

    # --- MODOS ALBUM / BUTTONS / TEXT ---
    tg_txt_path = edition_dir / "editorial" / "telegram.txt"
    if not tg_txt_path.exists():
        raise RuntimeError(f"Falta {tg_txt_path}.")
    full_text = tg_txt_path.read_text(encoding="utf-8").strip()

    slides = sorted(social_dir.glob("slide_*.png")) if (raw_mode == "album" and social_dir.exists()) else []
    caption_in_album = bool(slides) and len(full_text) <= TG_CAPTION_LIMIT and keyboard is None
    send_followup = (not slides) or (not caption_in_album)
    msg_chunks = split_message(full_text) if send_followup else []
    batches = [slides[i:i + TG_ALBUM_MAX] for i in range(0, len(slides), TG_ALBUM_MAX)]

    plan = {
        "slate_date": slate_date,
        "chat_masked": _mask_chat_id(chat_id) if chat_id else "(sin configurar)",
        "slides": [p.name for p in slides],
        "album_batches": len(batches),
        "total_kb": sum(p.stat().st_size for p in slides) // 1024,
        "text_chars": len(full_text),
        "caption_in_album": caption_in_album,
        "followup_messages": len(msg_chunks),
        "buttons": button_labels,
        "tg_mode": raw_mode,
        "already_sent": already,
    }
    if dry_run:
        plan["status"] = "dry_run"
        return plan
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID en .env.")

    for b_idx, batch in enumerate(batches):
        url = TG_API_BASE.format(token=token, method="sendMediaGroup")
        media_spec = []
        with ExitStack() as stack:
            files = {}
            for s_idx, png_path in enumerate(batch):
                attach_key = f"photo_{s_idx}"
                fh = stack.enter_context(png_path.open("rb"))
                files[attach_key] = (png_path.name, fh, "image/png")
                item: dict = {"type": "photo", "media": f"attach://{attach_key}"}
                if b_idx == 0 and s_idx == 0:
                    item["caption"] = full_text if caption_in_album else (full_text.splitlines()[0][:200] if full_text else f"El Acta · {slate_date}")
                media_spec.append(item)
            try:
                r = requests.post(
                    url,
                    data={"chat_id": str(chat_id), "media": json.dumps(media_spec, ensure_ascii=False)},
                    files=files,
                    timeout=60,
                )
            except requests.RequestException as exc:
                raise RuntimeError(f"Error de red enviando álbum: {_sanitize(str(exc), token)}") from None
            try:
                body = r.json()
            except Exception:
                body = {}
            if r.status_code != 200 or not body.get("ok"):
                desc = body.get("description") or f"HTTP {r.status_code}"
                raise RuntimeError(f"Telegram rechazó sendMediaGroup: {_sanitize(str(desc), token)}")

    for i, chunk in enumerate(msg_chunks):
        payload: dict = {
            "chat_id": str(chat_id),
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if keyboard and i == len(msg_chunks) - 1:
            payload["reply_markup"] = keyboard
        _post_json(token, "sendMessage", payload)

    if slides and caption_in_album:
        sent_mode = "album+caption"
    elif slides and keyboard:
        sent_mode = "album+buttons"
    elif slides:
        sent_mode = "album+text"
    elif keyboard:
        sent_mode = "buttons"
    else:
        sent_mode = "text"

    if ledger_path is not None:
        mark_telegram_sent(slate_date, chat_id, sent_mode, path=ledger_path)
    else:
        mark_telegram_sent(slate_date, chat_id, sent_mode)
    plan["status"] = "sent"
    plan["mode"] = sent_mode
    return plan
