from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from core.publisher.instagram import (
    build_caption_from_daily,
    build_caption_from_lupa,
    build_caption_from_previa,
)

ROOT_DIR = Path(__file__).resolve().parents[2]
CONTENT_DIR = ROOT_DIR / "content"
STATE_PATH = ROOT_DIR / "state" / "published.json"
MADRID_TZ = ZoneInfo("Europe/Madrid")

TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
CREATOR_INFO_URL = "https://open.tiktokapis.com/v2/post/publish/creator_info/query/"
DIRECT_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
INBOX_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
STATUS_URL = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"

VALID_SLOTS = ("daily", "lupa", "previa")
VALID_MODES = ("inbox", "direct")
VALID_PRIVACY = (
    "SELF_ONLY",
    "MUTUAL_FOLLOW_FRIENDS",
    "FOLLOWER_OF_CREATOR",
    "PUBLIC_TO_EVERYONE",
)

MAX_TITLE_UTF16 = 2200
SINGLE_CHUNK_MAX = 64_000_000   # 64 MB en decimal
DEFAULT_CHUNK_SIZE = 10_000_000 # 10 MB (dentro del rango 5–64 MB de TikTok)
TERMINAL_OK = {"PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"}


def _sanitize(text: str, *secrets: str) -> str:
    out = str(text)
    for sec in secrets:
        if sec:
            out = out.replace(sec, "***")
    return out


def _truncate_utf16(text: str, max_units: int = MAX_TITLE_UTF16) -> str:
    units = 0
    out: list[str] = []
    for ch in text:
        ch_units = len(ch.encode("utf-16-le")) // 2
        if units + ch_units > max_units:
            break
        out.append(ch)
        units += ch_units
    return "".join(out).rstrip()


def _parse_json(resp: requests.Response) -> dict[str, Any]:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {"raw": data}
    except Exception:
        return {"raw": (resp.text or "")[:400]}


def _check_tiktok_error(resp: requests.Response, data: dict[str, Any], *secrets: str) -> None:
    err = data.get("error")
    if isinstance(err, dict):
        code = str(err.get("code") or "")
        if code and code != "ok":
            msg = err.get("message") or ""
            log_id = err.get("log_id") or ""
            raise RuntimeError(
                _sanitize(f"TikTok API {code}: {msg} (log_id={log_id})", *secrets)
            )
    elif isinstance(err, str) and err:
        desc = data.get("error_description") or ""
        raise RuntimeError(_sanitize(f"TikTok OAuth {err}: {desc}", *secrets))
    if resp.status_code >= 400:
        raise RuntimeError(
            _sanitize(f"HTTP {resp.status_code}: {json.dumps(data, ensure_ascii=False)[:350]}", *secrets)
        )


def _compute_chunks(video_size: int) -> tuple[int, int]:
    if video_size <= 0:
        raise ValueError("El archivo MP4 está vacío.")
    if video_size <= SINGLE_CHUNK_MAX:
        return video_size, 1
    chunk_size = DEFAULT_CHUNK_SIZE
    return chunk_size, video_size // chunk_size


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".published_", suffix=".tmp", dir=str(STATE_PATH.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, STATE_PATH)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def find_existing_upload(
    state: dict[str, Any], target_date: str, slot: str
) -> dict[str, Any] | None:
    entries = state.get("tiktok", {}).get(target_date, [])
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("slot") == slot:
            return entry
    return None


def refresh_access_token(
    client_key: str, client_secret: str, refresh_token: str
) -> dict[str, Any]:
    resp = requests.post(
        TOKEN_URL,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        },
        timeout=30,
    )
    data = _parse_json(resp)
    _check_tiktok_error(resp, data, client_secret, refresh_token)
    access_token = str(data.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("TikTok no devolvió access_token al renovar.")
    new_refresh = str(data.get("refresh_token") or "").strip()
    if new_refresh and new_refresh != refresh_token:
        print(
            "AVISO: TikTok ha rotado el refresh_token. Actualiza el secret "
            "TIKTOK_REFRESH_TOKEN en GitHub para evitar fallos en futuras ejecuciones.",
            file=sys.stderr,
        )
    return data


def query_creator_info(access_token: str, *secrets: str) -> dict[str, Any]:
    resp = requests.post(
        CREATOR_INFO_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        timeout=30,
    )
    data = _parse_json(resp)
    _check_tiktok_error(resp, data, access_token, *secrets)
    return data.get("data") or {}


def init_video_upload(
    access_token: str,
    mode: str,
    video_size: int,
    title: str,
    privacy: str,
    *secrets: str,
) -> tuple[str, str, int, int]:
    chunk_size, total_chunks = _compute_chunks(video_size)
    payload: dict[str, Any] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }
    }
    if mode == "direct":
        url = DIRECT_INIT_URL
        payload["post_info"] = {
            "title": _truncate_utf16(title),
            "privacy_level": privacy,
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        }
    else:
        url = INBOX_INIT_URL

    resp = requests.post(
        url,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        json=payload,
        timeout=30,
    )
    data = _parse_json(resp)
    _check_tiktok_error(resp, data, access_token, *secrets)

    block = data.get("data") or {}
    publish_id = str(block.get("publish_id") or "").strip()
    upload_url = str(block.get("upload_url") or "").strip()
    if not publish_id or not upload_url:
        raise RuntimeError(
            _sanitize(
                f"Respuesta inesperada de init ({mode}): {json.dumps(data, ensure_ascii=False)[:300]}",
                access_token,
                *secrets,
            )
        )
    return publish_id, upload_url, chunk_size, total_chunks


def upload_file_chunks(
    upload_url: str,
    video_path: Path,
    video_size: int,
    chunk_size: int,
    total_chunks: int,
) -> None:
    with video_path.open("rb") as fh:
        for idx in range(total_chunks):
            start = idx * chunk_size
            end = (video_size - 1) if idx == total_chunks - 1 else (start + chunk_size - 1)
            length = end - start + 1
            blob = fh.read(length)
            if len(blob) != length:
                raise RuntimeError(
                    f"Lectura incompleta del MP4 en chunk {idx + 1}/{total_chunks} "
                    f"({len(blob)} != {length} bytes)."
                )
            resp = requests.put(
                upload_url,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(length),
                    "Content-Range": f"bytes {start}-{end}/{video_size}",
                },
                data=blob,
                timeout=(30, 300),
            )
            if resp.status_code not in (200, 201, 206):
                raise RuntimeError(
                    f"Fallo subiendo chunk {idx + 1}/{total_chunks}: "
                    f"HTTP {resp.status_code} {(resp.text or '')[:300]}"
                )


def poll_publish_status(
    access_token: str,
    publish_id: str,
    *secrets: str,
    timeout_s: int = 180,
    interval_s: int = 5,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while True:
        resp = requests.post(
            STATUS_URL,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            json={"publish_id": publish_id},
            timeout=30,
        )
        data = _parse_json(resp)
        _check_tiktok_error(resp, data, access_token, *secrets)
        last = data.get("data") or {}
        status = str(last.get("status") or "")
        if status in TERMINAL_OK:
            return last
        if status == "FAILED":
            reason = last.get("fail_reason") or "sin detalle"
            raise RuntimeError(f"TikTok marcó FAILED para {publish_id}: {reason}")
        if time.monotonic() >= deadline:
            return last
        time.sleep(interval_s)


def _resolve_slot_inputs(
    slot: str,
    target_date: str,
    video_override: Path | None,
    text_override: Path | None,
) -> tuple[Path | None, str | None]:
    day_dir = CONTENT_DIR / "nba" / target_date
    previa_dir = CONTENT_DIR / "nba" / "_previews" / target_date

    if slot == "daily":
        video_path = video_override or (day_dir / "social" / "reel_9x16.mp4")
        edition_path = day_dir / "edition.json"
        if not edition_path.exists():
            raise FileNotFoundError(f"No existe {edition_path}")
        return video_path, build_caption_from_daily(edition_path, target_date)

    if slot == "lupa":
        video_path = video_override or (day_dir / "lupa" / "lupa_9x16.mp4")
        text_path = text_override or (day_dir / "lupa" / "lupa.txt")
        if not text_path.exists():
            raise FileNotFoundError(f"No existe el texto {text_path}")
        return video_path, build_caption_from_lupa(text_path, target_date)

    previa_json = previa_dir / "previa.json"
    if previa_json.exists():
        pdata = json.loads(previa_json.read_text(encoding="utf-8"))
        if int(pdata.get("games_count", len(pdata.get("games") or []))) == 0:
            return None, None
    video_path = video_override or (previa_dir / "previa_9x16.mp4")
    text_path = text_override or (previa_dir / "previa.txt")
    if not text_path.exists():
        raise FileNotFoundError(f"No existe el texto {text_path}")
    return video_path, build_caption_from_previa(text_path, target_date)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Publicar vídeo 9:16 en TikTok (API v2)")
    parser.add_argument("--date", help="Fecha NBA YYYY-MM-DD")
    parser.add_argument("--slot", choices=VALID_SLOTS, help="Franja editorial")
    parser.add_argument(
        "--mode",
        choices=VALID_MODES,
        default=(os.environ.get("TIKTOK_MODE") or "inbox").strip().lower(),
        help="inbox=borrador en bandeja (video.upload) | direct=post directo (video.publish)",
    )
    parser.add_argument(
        "--privacy",
        choices=VALID_PRIVACY,
        default=(os.environ.get("TIKTOK_PRIVACY") or "SELF_ONLY").strip().upper(),
        help="Solo aplica en --mode direct (apps sin auditar requieren SELF_ONLY)",
    )
    parser.add_argument("--video-path", type=Path, help="Ruta alternativa al MP4")
    parser.add_argument("--text-path", type=Path, help="Ruta alternativa a lupa.txt o previa.txt")
    parser.add_argument("--force", action="store_true", help="Subir aunque ya figure en state")
    parser.add_argument("--dry-run", action="store_true", help="Validar vídeo y metadatos sin subir")
    parser.add_argument("--no-wait", action="store_true", help="No esperar a status/fetch")
    parser.add_argument(
        "--check-token",
        action="store_true",
        help="Renovar access_token y consultar creator_info sin subir vídeo",
    )
    return parser


def main() -> int:
    args = _build_parser().parse_args()

    client_key = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()

    if args.check_token:
        missing = [
            name
            for name, val in (
                ("TIKTOK_CLIENT_KEY", client_key),
                ("TIKTOK_CLIENT_SECRET", client_secret),
                ("TIKTOK_REFRESH_TOKEN", refresh_token),
            )
            if not val
        ]
        if missing:
            print(f"ERROR: faltan variables de entorno: {', '.join(missing)}", file=sys.stderr)
            return 1
        try:
            tok = refresh_access_token(client_key, client_secret, refresh_token)
            access_token = str(tok["access_token"])
            print("OK refresh_token válido.")
            print(f"Scopes concedidos: {tok.get('scope', '(no devuelto)')}")
            print(f"open_id presente: {'sí' if tok.get('open_id') else 'no'}")
            print(f"access_token expira en: {tok.get('expires_in', '?')} s")
            print(f"refresh_token expira en: {tok.get('refresh_expires_in', '?')} s")
            if "video.publish" in str(tok.get("scope") or ""):
                info = query_creator_info(access_token, client_secret, refresh_token)
                print(
                    f"creator_info privacy_level_options: "
                    f"{info.get('privacy_level_options', [])}"
                )
        except Exception as exc:
            print(
                f"ERROR check-token: {_sanitize(str(exc), client_secret, refresh_token)}",
                file=sys.stderr,
            )
            return 1
        return 0

    if not args.date or not args.slot:
        print("ERROR: se requieren --date y --slot (o usar --check-token).", file=sys.stderr)
        return 1

    try:
        video_path, caption = _resolve_slot_inputs(
            args.slot, args.date, args.video_path, args.text_path
        )
    except Exception as exc:
        print(f"ERROR preparando datos ({args.date}/{args.slot}): {exc}", file=sys.stderr)
        return 1

    if video_path is None:
        print(f"SKIP: TikTok (previa/{args.date}) sin partidos programados.")
        return 0
    if not video_path.exists():
        print(f"ERROR: no existe el vídeo {video_path}", file=sys.stderr)
        return 1

    assert caption is not None
    title = _truncate_utf16(caption)
    video_size = video_path.stat().st_size
    chunk_size, total_chunks = _compute_chunks(video_size)

    state = load_state()
    existing = find_existing_upload(state, args.date, args.slot)
    if existing and not args.force and not args.dry_run:
        print(
            f"SKIP: TikTok ({args.date}/{args.slot}) ya subido -> "
            f"{existing.get('publish_id', existing.get('status', 'ok'))}"
        )
        return 0

    env_status = {
        "TIKTOK_CLIENT_KEY": bool(client_key),
        "TIKTOK_CLIENT_SECRET": bool(client_secret),
        "TIKTOK_REFRESH_TOKEN": bool(refresh_token),
    }

    if args.dry_run:
        print(f"DRY-RUN OK · {args.date}/{args.slot}")
        print(f"Vídeo: {video_path} ({video_size / (1024 * 1024):.2f} MB)")
        print(f"Modo: {args.mode} · Privacidad (solo direct): {args.privacy}")
        print(f"Chunks: {total_chunks} x {chunk_size} bytes")
        print(f"Ya subido en state: {'sí' if existing else 'no'}")
        print(f"Secrets presentes en entorno: {env_status}")
        print(f"Título/caption ({len(title)} chars):\n---\n{title}\n---")
        return 0

    missing = [name for name, ok in env_status.items() if not ok]
    if missing:
        print(f"ERROR: faltan variables de entorno: {', '.join(missing)}", file=sys.stderr)
        return 1

    try:
        tok = refresh_access_token(client_key, client_secret, refresh_token)
        access_token = str(tok["access_token"])
        if args.mode == "direct":
            info = query_creator_info(access_token, client_secret, refresh_token)
            allowed = info.get("privacy_level_options") or []
            if allowed and args.privacy not in allowed:
                raise RuntimeError(
                    f"Privacidad '{args.privacy}' no permitida para esta cuenta "
                    f"(opciones devueltas: {allowed})."
                )
        publish_id, upload_url, chunk_size, total_chunks = init_video_upload(
            access_token,
            args.mode,
            video_size,
            title,
            args.privacy,
            client_secret,
            refresh_token,
        )
        print(f"Subida TikTok iniciada ({args.mode}): publish_id={publish_id}")
        upload_file_chunks(upload_url, video_path, video_size, chunk_size, total_chunks)
        print("Chunks enviados correctamente.")
        status_data: dict[str, Any] = {"status": "UPLOADED"}
        if not args.no_wait:
            status_data = poll_publish_status(
                access_token, publish_id, client_secret, refresh_token
            )
    except Exception as exc:
        print(
            f"ERROR TikTok ({args.date}/{args.slot}): "
            f"{_sanitize(str(exc), client_secret, refresh_token)}",
            file=sys.stderr,
        )
        return 1

    try:
        rel_video = str(video_path.resolve().relative_to(ROOT_DIR))
    except ValueError:
        rel_video = str(video_path)

    post_ids = status_data.get("publicaly_available_post_id") or []
    state.setdefault("tiktok", {}).setdefault(args.date, []).append(
        {
            "slot": args.slot,
            "mode": args.mode,
            "privacy": args.privacy if args.mode == "direct" else "INBOX_DRAFT",
            "publish_id": publish_id,
            "status": status_data.get("status", "UNKNOWN"),
            "post_ids": post_ids,
            "video_path": rel_video,
            "uploaded_at": datetime.now(MADRID_TZ).isoformat(),
        }
    )
    save_state(state)
    print(
        f"OK TikTok ({args.slot}, {args.mode}, status={status_data.get('status')}): "
        f"publish_id={publish_id}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
