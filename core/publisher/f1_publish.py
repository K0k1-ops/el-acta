from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from core.config import CONTENT_DIR
from core.env import load_env
from core.publisher.f1_caption import (
    MAX_TG_CAPTION_UTF16,
    build_social_caption,
    build_telegram_caption,
    build_youtube_metadata,
    utf16_len,
)
from core.publisher.f1_state import (
    DEFAULT_F1_LEDGER_PATH,
    _block_slot,
    compute_payload_hash,
    load_f1_ledger,
    save_f1_ledger,
)

MADRID_TZ = ZoneInfo("Europe/Madrid")
TG_API_BASE = "https://api.telegram.org/bot{token}/{method}"
DEFAULT_SITE_URL = "https://el-acta.eric-mudarra.workers.dev"
MAX_FILE_BYTES = 49 * 1024 * 1024
MAX_AUTO_ATTEMPTS = 3
VALID_CHANNELS = ("telegram", "youtube", "tiktok_tg", "instagram")
WEB_OK_STATUSES = {"deployed", "sent", "published", "ok"}


def _now_es_iso() -> str:
    return datetime.now(MADRID_TZ).isoformat(timespec="seconds")


def _sanitize(text: str, *secrets: str) -> str:
    out = str(text or "")
    for sec in secrets:
        if sec:
            out = out.replace(sec, "***")
    return out


def _mask_chat(chat_id: str) -> str:
    s = str(chat_id or "")
    return "***" if len(s) <= 4 else f"{s[:3]}***{s[-2:]}"


def _ig_api_base(token: str) -> str:
    base = os.environ.get("IG_GRAPH_BASE", "").strip().rstrip("/")
    if not base:
        if token.startswith("IG"):
            base = "https://graph.instagram.com"
        else:
            base = "https://graph.facebook.com"
    if not base.startswith("https://"):
        raise ValueError(f"IG_GRAPH_BASE debe empezar por https:// (actual: {base})")
    ver = os.environ.get("IG_API_VERSION", "").strip().strip("/")
    return f"{base}/{ver}" if ver else base


def _resolve_block_dir(season: int | str, gp_slug: str, block: str) -> Path:
    return CONTENT_DIR / "f1" / str(season) / gp_slug / block


def _list_carousel(b_dir: Path) -> list[Path]:
    c_dir = b_dir / "carousel"
    if not c_dir.is_dir():
        return []
    manifest = c_dir / "manifest.json"
    if manifest.is_file():
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            names = [str(n).strip() for n in (data.get("slides") or []) if str(n).strip()]
            files = [c_dir / n for n in names if (c_dir / n).is_file()]
            if files:
                return files
        except Exception:
            pass
    return sorted(p for p in c_dir.glob("slide_*.jpg") if p.is_file())


def _is_web_deployed(slot: dict[str, Any]) -> bool:
    web = (slot.get("channels") or {}).get("web") or {}
    return str(web.get("status") or "").lower() in WEB_OK_STATUSES or bool(web.get("url"))


def _should_skip_channel(
    slot: dict[str, Any],
    channel: str,
    force: bool,
    auto_pending: bool,
) -> tuple[bool, str]:
    if force:
        return False, ""
    ch = (slot.get("channels") or {}).get(channel) or {}
    status = str(ch.get("status") or "").lower()
    if status == "sent":
        return True, f"ya enviado ({ch.get('url') or 'OK'})"
    if auto_pending and int(ch.get("attempts") or 0) >= MAX_AUTO_ATTEMPTS:
        return True, f"límite automático alcanzado ({ch.get('attempts')}/{MAX_AUTO_ATTEMPTS} intentos)"
    return False, ""


def _save_channel_result(
    ledger_path: Path,
    season: int | str,
    gp_slug: str,
    block: str,
    channel: str,
    status: str,
    payload_hash: str,
    url: str | None = None,
    error: str | None = None,
) -> None:
    ledger = load_f1_ledger(ledger_path)
    slot = _block_slot(ledger, season, gp_slug, block)
    channels = slot.setdefault("channels", {})
    ch = channels.setdefault(channel, {})
    ch["status"] = status
    ch["updated_at"] = _now_es_iso()
    ch["payload_hash"] = payload_hash
    if status == "failed":
        ch["attempts"] = int(ch.get("attempts") or 0) + 1
        ch["error"] = str(error or "")[:400]
    elif status == "sent":
        ch["attempts"] = int(ch.get("attempts") or 0) + 1
        ch.pop("error", None)
        if url:
            ch["url"] = url
    save_f1_ledger(ledger, ledger_path)


def _send_telegram_main(
    event: dict[str, Any],
    b_dir: Path,
    public_url: str,
    dry_run: bool,
) -> str | None:
    slides = _list_carousel(b_dir)
    if not slides:
        raise FileNotFoundError(f"No hay portada slide_01.jpg en {b_dir / 'carousel'}")
    cover = slides[0]
    caption = build_telegram_caption(event, public_url)

    season = event.get("season", "")
    gp_slug = str(event.get("gp_slug") or "")
    block = str(event.get("block") or "")
    block_label = str(event.get("block_label") or block.capitalize())
    base = public_url.rstrip("/")
    keyboard = None
    if base:
        keyboard = {
            "inline_keyboard": [
                [{"text": f"Ver {block_label} en la web", "url": f"{base}/f1/{season}/{gp_slug}/{block}/index.html"}],
                [
                    {"text": "GP completo", "url": f"{base}/f1/{season}/{gp_slug}/index.html"},
                    {"text": "Archivo F1", "url": f"{base}/f1/index.html"},
                ],
                [{"text": "Portada NBA", "url": f"{base}/"}],
            ]
        }

    if dry_run:
        print(f"  [DRY-RUN telegram] portada={cover.name} ({cover.stat().st_size // 1024} KB) | UTF-16={utf16_len(caption)}/{MAX_TG_CAPTION_UTF16}")
        print(f"    botones={len(keyboard['inline_keyboard']) if keyboard else 0} filas")
        for ln in caption.splitlines()[:6]:
            print(f"    | {ln}")
        return "dry-run"

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")

    mime = "image/png" if cover.suffix.lower() == ".png" else "image/jpeg"
    data: dict[str, str] = {"chat_id": chat_id, "caption": caption}
    if keyboard:
        data["reply_markup"] = json.dumps(keyboard, ensure_ascii=False)
    url = TG_API_BASE.format(token=token, method="sendPhoto")
    with cover.open("rb") as fh:
        try:
            r = requests.post(url, data=data, files={"photo": (cover.name, fh, mime)}, timeout=40)
        except requests.RequestException as exc:
            raise RuntimeError(f"Error de red sendPhoto F1: {_sanitize(str(exc), token)}") from None
    body = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
    if r.status_code != 200 or not body.get("ok"):
        desc = body.get("description") or f"HTTP {r.status_code}"
        raise RuntimeError(f"Telegram rechazó sendPhoto F1: {_sanitize(str(desc), token)}")
    print(f"  [OK telegram] enviado a {_mask_chat(chat_id)}")
    return f"tg:{_mask_chat(chat_id)}"


def _send_tiktok_private_tg(
    event: dict[str, Any],
    b_dir: Path,
    public_url: str,
    dry_run: bool,
) -> str | None:
    from core.publisher.tiktok_telegram import (
        send_document,
        send_media_group_documents,
        send_text,
    )

    slides = _list_carousel(b_dir)
    reel = b_dir / "reel.mp4"
    if not slides:
        raise FileNotFoundError(f"No hay láminas 4:5 en {b_dir / 'carousel'}")
    if not reel.is_file():
        raise FileNotFoundError(f"No existe {reel}")
    if reel.stat().st_size > MAX_FILE_BYTES:
        raise RuntimeError(f"reel.mp4 supera 49 MB ({reel.stat().st_size / (1024*1024):.1f} MB)")

    caption = build_social_caption(event, public_url, platform="tiktok")
    cap_len = utf16_len(caption)
    extra_msg = cap_len > MAX_TG_CAPTION_UTF16

    if dry_run:
        kb = sum(p.stat().st_size for p in slides) // 1024
        mb = reel.stat().st_size / (1024 * 1024)
        print(f"  [DRY-RUN tiktok_tg] carrusel={len(slides)} JPG ({kb} KB) + reel={reel.name} ({mb:.2f} MB) | caption={cap_len} UTF-16 ({'mensaje aparte' if extra_msg else 'inline'})")
        return "dry-run"

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise RuntimeError("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID.")

    inline_cap = "" if extra_msg else caption
    if len(slides) == 1:
        send_document(token, chat_id, slides[0], inline_cap)
    else:
        send_media_group_documents(token, chat_id, slides, inline_cap)
    if extra_msg:
        send_text(token, chat_id, caption)

    send_document(token, chat_id, reel, f"El Acta · F1 · {event.get('event_name')} ({event.get('block_label')}) · 9:16")
    print(f"  [OK tiktok_tg] {len(slides)} láminas + reel.mp4 enviados a {_mask_chat(chat_id)}")
    return f"tg_tiktok:{_mask_chat(chat_id)}"


def _send_youtube_short(
    event: dict[str, Any],
    b_dir: Path,
    public_url: str,
    privacy: str,
    dry_run: bool,
) -> str | None:
    from core.publisher.youtube import get_access_token, upload_video

    reel = b_dir / "reel.mp4"
    if not reel.is_file():
        raise FileNotFoundError(f"No existe {reel}")
    meta = build_youtube_metadata(event, public_url, privacy=privacy)

    if dry_run:
        mb = reel.stat().st_size / (1024 * 1024)
        print(f"  [DRY-RUN youtube] vídeo={reel.name} ({mb:.2f} MB) | privacy={privacy} | título ({len(meta['snippet']['title'])}/100)={meta['snippet']['title']!r}")
        return "dry-run"

    cid = os.environ.get("YT_CLIENT_ID", "").strip()
    csec = os.environ.get("YT_CLIENT_SECRET", "").strip()
    rtok = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    if not (cid and csec and rtok):
        raise RuntimeError("Faltan secrets YT_CLIENT_ID, YT_CLIENT_SECRET o YT_REFRESH_TOKEN.")

    try:
        access_token = get_access_token(cid, csec, rtok)
        video_id = upload_video(access_token, reel, meta)
    except Exception as exc:
        raise RuntimeError(_sanitize(str(exc), cid, csec, rtok)) from None
    url = f"https://youtube.com/shorts/{video_id}"
    print(f"  [OK youtube] Short subido ({privacy}): {url}")
    return url


def _check_public_url(url: str, retries: int = 3, delay_s: float = 10.0) -> None:
    last_err = ""
    for attempt in range(1, retries + 1):
        try:
            r = requests.head(url, allow_redirects=True, timeout=20)
            if r.status_code == 200:
                return
            r2 = requests.get(url, headers={"Range": "bytes=0-1023"}, allow_redirects=True, timeout=20)
            if r2.status_code in (200, 206):
                return
            last_err = f"HTTP {r.status_code}/{r2.status_code}"
        except requests.RequestException as exc:
            last_err = str(exc)
        if attempt < retries:
            time.sleep(delay_s)
    raise RuntimeError(f"URL pública no accesible ({url}): {last_err}")


def _send_instagram_reel(
    event: dict[str, Any],
    b_dir: Path,
    public_url: str,
    dry_run: bool,
) -> str | None:
    reel = b_dir / "reel.mp4"
    if not reel.is_file():
        raise FileNotFoundError(f"No existe {reel}")
    base = public_url.rstrip("/")
    season = event.get("season", "")
    gp_slug = str(event.get("gp_slug") or "")
    block = str(event.get("block") or "")
    video_url = f"{base}/f1/{season}/{gp_slug}/{block}/reel.mp4" if base else ""
    caption = build_social_caption(event, public_url, platform="instagram")

    if dry_run:
        print(f"  [DRY-RUN instagram] video_url={video_url} | caption={len(caption)}/2200 chars")
        return "dry-run"

    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    ig_user_id = os.environ.get("IG_USER_ID", "").strip()
    if not token:
        raise RuntimeError("Falta IG_ACCESS_TOKEN.")
    if not video_url.startswith("https://"):
        raise RuntimeError(f"PUBLIC_SITE_URL inválido para Instagram: {video_url}")

    _check_public_url(video_url, retries=3, delay_s=10.0)
    api_base = _ig_api_base(token)

    if not ig_user_id:
        r_me = requests.get(f"{api_base}/me", params={"fields": "user_id,id", "access_token": token}, timeout=20)
        body_me = r_me.json() if "json" in r_me.headers.get("Content-Type", "") else {}
        ig_user_id = str(body_me.get("user_id") or body_me.get("id") or "").strip()
        if not ig_user_id:
            raise RuntimeError(f"No se pudo resolver IG_USER_ID: {_sanitize(r_me.text[:250], token)}")

    r_create = requests.post(
        f"{api_base}/{ig_user_id}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": "true",
            "access_token": token,
        },
        timeout=40,
    )
    body_c = r_create.json() if "json" in r_create.headers.get("Content-Type", "") else {}
    creation_id = str(body_c.get("id") or "").strip()
    if r_create.status_code != 200 or not creation_id:
        raise RuntimeError(f"Instagram create_reel falló ({r_create.status_code}): {_sanitize(r_create.text[:300], token)}")

    # Polling del procesamiento de vídeo
    deadline = time.time() + 180
    while time.time() < deadline:
        r_st = requests.get(
            f"{api_base}/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
            timeout=20,
        )
        b_st = r_st.json() if "json" in r_st.headers.get("Content-Type", "") else {}
        sc = str(b_st.get("status_code") or "").upper()
        if sc == "FINISHED":
            break
        if sc in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram container {creation_id} terminó en {sc}: {_sanitize(str(b_st), token)}")
        time.sleep(5)
    else:
        raise RuntimeError(f"Timeout esperando contenedor Instagram {creation_id}")

    r_pub = requests.post(
        f"{api_base}/{ig_user_id}/media_publish",
        data={"creation_id": creation_id, "access_token": token},
        timeout=40,
    )
    body_p = r_pub.json() if "json" in r_pub.headers.get("Content-Type", "") else {}
    media_id = str(body_p.get("id") or "").strip()
    if r_pub.status_code != 200 or not media_id:
        raise RuntimeError(f"Instagram media_publish falló ({r_pub.status_code}): {_sanitize(r_pub.text[:300], token)}")

    permalink = ""
    try:
        r_pm = requests.get(f"{api_base}/{media_id}", params={"fields": "permalink", "access_token": token}, timeout=20)
        if r_pm.status_code == 200:
            permalink = str((r_pm.json() or {}).get("permalink") or "").strip()
    except Exception:
        pass
    out_url = permalink or f"ig:{media_id}"
    print(f"  [OK instagram] Reel publicado: {out_url}")
    return out_url


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Publicador multicanal aislado para F1 (state/f1_published.json).")
    parser.add_argument("--season", required=True)
    parser.add_argument("--gp", default="", help="gp_slug (vacío en --auto-pending para escanear la temporada)")
    parser.add_argument("--blocks", default="", help="Bloques separados por coma (vacío = todos)")
    parser.add_argument("--channel", required=True, choices=(*VALID_CHANNELS, "all"))
    parser.add_argument("--privacy", default="private", choices=("private", "unlisted", "public"))
    parser.add_argument("--auto-pending", action="store_true", help="Solo envía bloques con web desplegada y canales pendientes (máx 3 intentos)")
    parser.add_argument("--write-captions", action="store_true", help="Guarda caption.txt en disco al ejecutar")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_F1_LEDGER_PATH)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    public_url = (
        os.environ.get("PUBLIC_SITE_URL", "").strip()
        or os.environ.get("SITE_URL", "").strip()
        or DEFAULT_SITE_URL
    )
    channels = list(VALID_CHANNELS) if args.channel == "all" else [args.channel]
    block_filter = {b.strip().lower() for b in args.blocks.split(",") if b.strip()}

    ledger = load_f1_ledger(args.ledger)
    season_map = (ledger.get("seasons") or {}).get(str(args.season)) or {}

    targets: list[tuple[str, str, dict[str, Any]]] = []
    if args.gp:
        blocks_in_ledger = ((season_map.get(args.gp) or {}).get("blocks") or {})
        gp_dir = CONTENT_DIR / "f1" / str(args.season) / args.gp
        candidate_blocks = sorted(block_filter) if block_filter else [
            b for b in ("viernes", "sabado", "carrera", "lupa")
            if (gp_dir / b / "event.json").is_file()
        ]
        for b in candidate_blocks:
            slot = blocks_in_ledger.get(b) or {}
            targets.append((args.gp, b, slot))
    elif args.auto_pending:
        for gp_slug in sorted(season_map.keys()):
            bmap = (season_map.get(gp_slug) or {}).get("blocks") or {}
            for b in ("viernes", "sabado", "carrera", "lupa"):
                if block_filter and b not in block_filter:
                    continue
                if b in bmap:
                    targets.append((gp_slug, b, bmap[b]))
    else:
        print("[ERROR] Indica --gp <gp_slug> o --auto-pending.")
        return 1

    if not targets:
        print(f"SKIP: sin bloques F1 pendientes para temporada {args.season}.")
        return 0

    any_error = False
    for gp_slug, block, slot in targets:
        b_dir = _resolve_block_dir(args.season, gp_slug, block)
        ev_path = b_dir / "event.json"
        if not ev_path.is_file():
            print(f"[SKIP] Falta {ev_path}")
            continue
        event = json.loads(ev_path.read_text(encoding="utf-8"))
        p_hash = compute_payload_hash(event)

        if args.auto_pending and not args.dry_run and not _is_web_deployed(slot):
            print(f"[SKIP] {gp_slug}/{block}: web aún no desplegada.")
            continue

        if args.write_captions and not args.dry_run:
            cap_text = build_social_caption(event, public_url, platform="instagram")
            (b_dir / "caption.txt").write_text(cap_text + "\n", encoding="utf-8")

        for ch in channels:
            skip, reason = _should_skip_channel(slot, ch, force=args.force, auto_pending=args.auto_pending)
            if skip and not args.dry_run:
                print(f"[SKIP] {gp_slug}/{block} [{ch}]: {reason}")
                continue

            if ch == "instagram" and not args.dry_run:
                if not os.environ.get("IG_ACCESS_TOKEN", "").strip() and not os.environ.get("IG_USER_ID", "").strip():
                    print(f"[SKIP] {gp_slug}/{block} [instagram]: secrets IG_* sin configurar.")
                    continue
            if ch == "tiktok_tg" and not args.dry_run:
                if not os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip():
                    print(f"[SKIP] {gp_slug}/{block} [tiktok_tg]: TELEGRAM_TIKTOK_CHAT_ID sin configurar.")
                    continue

            print(f"=== F1 Publish: {args.season}/{gp_slug}/{block} [{ch}] ===")
            try:
                if ch == "telegram":
                    res_url = _send_telegram_main(event, b_dir, public_url, args.dry_run)
                elif ch == "tiktok_tg":
                    res_url = _send_tiktok_private_tg(event, b_dir, public_url, args.dry_run)
                elif ch == "youtube":
                    res_url = _send_youtube_short(event, b_dir, public_url, args.privacy, args.dry_run)
                else:
                    res_url = _send_instagram_reel(event, b_dir, public_url, args.dry_run)

                if not args.dry_run:
                    _save_channel_result(
                        args.ledger, args.season, gp_slug, block, ch,
                        status="sent", payload_hash=p_hash, url=res_url,
                    )
            except Exception as exc:
                any_error = True
                err_msg = str(exc)
                print(f"  [ERROR {ch}] {err_msg}", file=sys.stderr)
                if not args.dry_run:
                    _save_channel_result(
                        args.ledger, args.season, gp_slug, block, ch,
                        status="failed", payload_hash=p_hash, error=err_msg,
                    )

    return 1 if any_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
