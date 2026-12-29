from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
CONTENT_DIR = ROOT_DIR / "content"
STATE_PATH = ROOT_DIR / "state" / "published.json"
TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
MADRID_TZ = ZoneInfo("Europe/Madrid")

VALID_PRIVACY = ("private", "unlisted", "public")
MAX_TITLE_LEN = 100
MAX_DESC_BYTES = 4900
HASHTAGS = "#NBA #Baloncesto #ElActa #Shorts"


def _clean_single_line(text: str) -> str:
    text = text.replace("<", "").replace(">", "")
    return re.sub(r"\s+", " ", text).strip()


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def _build_title(core_title: str) -> str:
    core_title = _clean_single_line(core_title)
    for suffix in (
        " | La lupa · El Acta #Shorts",
        " | El Acta #Shorts",
        " #Shorts",
    ):
        if len(core_title) + len(suffix) <= MAX_TITLE_LEN:
            return core_title + suffix

    suffix = "… #Shorts"
    limit = MAX_TITLE_LEN - len(suffix)
    cut = core_title[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:·-") + suffix


def build_metadata_from_lupa(
    lupa_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    raw = lupa_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {lupa_path}")

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]

    player = ""
    if len(lines) >= 2 and "·" in lines[1]:
        player = _clean_single_line(lines[1].split("·")[-1])

    central = ""
    for ln in lines:
        if ln.lower().startswith("dato central:"):
            central = _clean_single_line(ln.split(":", 1)[1].rstrip("."))
            break

    if player and central:
        core_title = f"{player}: {central}"
    elif central:
        core_title = central
    elif player:
        core_title = f"{player} · La lupa ({target_date})"
    else:
        core_title = f"La lupa NBA · {target_date}"

    title = _build_title(core_title)

    clean_body = raw.replace("<", "").replace(">", "").strip()
    description = f"{clean_body}\n\n{HASHTAGS}"
    if len(description.encode("utf-8")) > MAX_DESC_BYTES:
        tail = f"\n\n{HASHTAGS}"
        budget = MAX_DESC_BYTES - len(tail.encode("utf-8"))
        description = _truncate_utf8(clean_body, budget) + tail

    tags = ["NBA", "Baloncesto", "El Acta", "La lupa", "Shorts"]
    if player and len(player) <= 40:
        tags.insert(2, player)

    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "17",
            "defaultLanguage": "es",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }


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
        Path(tmp_name).unlink(missing_ok=True)
        raise


def find_existing_upload(
    state: dict[str, Any], target_date: str, slot: str
) -> dict[str, Any] | None:
    entries = state.get("youtube", {}).get(target_date, [])
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("slot") == slot and entry.get("video_id"):
            return entry
    return None


def _safe_error_detail(resp: requests.Response) -> str:
    try:
        data = resp.json()
    except ValueError:
        return resp.text[:300].strip() or "sin detalle"

    err = data.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("status") or "").strip()
        reasons = [
            str(item.get("reason"))
            for item in err.get("errors", [])
            if isinstance(item, dict) and item.get("reason")
        ]
        suffix = f" [{', '.join(reasons)}]" if reasons else ""
        return (msg + suffix).strip() or "error sin mensaje"

    desc = data.get("error_description") or str(err or "")
    return str(desc).strip() or "error sin detalle"


def get_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    resp = requests.post(
        TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=30,
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"OAuth token refresh falló ({resp.status_code}): {_safe_error_detail(resp)}"
        )
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError("La respuesta OAuth no incluyó access_token.")
    return str(token)


def upload_video(
    access_token: str, video_path: Path, metadata: dict[str, Any]
) -> str:
    file_size = video_path.stat().st_size
    if file_size <= 0:
        raise ValueError(f"El archivo de vídeo está vacío: {video_path}")

    init_resp = requests.post(
        UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        data=json.dumps(metadata, ensure_ascii=False).encode("utf-8"),
        timeout=60,
    )
    if init_resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Inicio de subida resumable falló ({init_resp.status_code}): "
            f"{_safe_error_detail(init_resp)}"
        )

    session_url = init_resp.headers.get("Location")
    if not session_url:
        raise RuntimeError("YouTube no devolvió cabecera Location para la subida.")

    with video_path.open("rb") as fh:
        put_resp = requests.put(
            session_url,
            data=fh,
            headers={
                "Content-Type": "video/mp4",
                "Content-Length": str(file_size),
            },
            timeout=300,
        )

    if put_resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Subida del MP4 falló ({put_resp.status_code}): "
            f"{_safe_error_detail(put_resp)}"
        )

    video_id = put_resp.json().get("id")
    if not video_id:
        raise RuntimeError("YouTube completó la subida pero no devolvió video_id.")
    return str(video_id)


def parse_args() -> argparse.Namespace:
    default_privacy = os.environ.get("YT_PRIVACY", "private").strip().lower() or "private"
    parser = argparse.ArgumentParser(
        description="Publica el reel 9:16 de El Acta en YouTube Shorts."
    )
    parser.add_argument("--date", required=True, help="Fecha NBA YYYY-MM-DD")
    parser.add_argument("--slot", default="lupa", help="Slot editorial (def: lupa)")
    parser.add_argument(
        "--privacy",
        choices=VALID_PRIVACY,
        default=default_privacy if default_privacy in VALID_PRIVACY else "private",
        help="Privacidad del vídeo (def: YT_PRIVACY o private)",
    )
    parser.add_argument("--video-path", type=Path, help="Ruta alternativa al MP4")
    parser.add_argument("--text-path", type=Path, help="Ruta alternativa a lupa.txt")
    parser.add_argument(
        "--force", action="store_true", help="Subir aunque ya figure en state/published.json"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Validar metadatos y archivo sin subir"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        datetime.strptime(args.date, "%Y-%m-%d")
    except ValueError:
        print(f"ERROR: fecha inválida '{args.date}' (esperado YYYY-MM-DD).", file=sys.stderr)
        return 2

    day_dir = CONTENT_DIR / "nba" / args.date
    video_path = args.video_path or (day_dir / "social" / "reel_9x16.mp4")
    text_path = args.text_path or (day_dir / "lupa" / "lupa.txt")

    if not video_path.exists():
        print(f"ERROR: no existe el vídeo {video_path}", file=sys.stderr)
        return 1
    if not text_path.exists():
        print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
        return 1

    state = load_state()
    existing = find_existing_upload(state, args.date, args.slot)
    if existing and not args.force and not args.dry_run:
        print(
            f"SKIP: YouTube ({args.date}/{args.slot}) ya subido -> "
            f"{existing.get('url') or existing.get('video_id')}"
        )
        return 0

    metadata = build_metadata_from_lupa(text_path, args.date, args.privacy)
    size_mb = video_path.stat().st_size / (1024 * 1024)

    env_status = {
        name: bool(os.environ.get(name, "").strip())
        for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
    }

    if args.dry_run:
        print(f"DRY-RUN OK · {args.date}/{args.slot}")
        print(f"Vídeo: {video_path} ({size_mb:.2f} MB)")
        print(f"Ya subido en state: {'sí' if existing else 'no'}")
        print(f"Secrets presentes en entorno: {env_status}")
        print("Metadatos:")
        print(json.dumps(metadata, ensure_ascii=False, indent=2))
        return 0

    missing = [k for k, ok in env_status.items() if not ok]
    if missing:
        print(
            f"ERROR: faltan variables de entorno de YouTube: {', '.join(missing)}",
            file=sys.stderr,
        )
        return 1

    try:
        access_token = get_access_token(
            os.environ["YT_CLIENT_ID"].strip(),
            os.environ["YT_CLIENT_SECRET"].strip(),
            os.environ["YT_REFRESH_TOKEN"].strip(),
        )
        video_id = upload_video(access_token, video_path, metadata)
    except Exception as exc:
        print(f"ERROR YouTube ({args.date}/{args.slot}): {exc}", file=sys.stderr)
        return 1

    url = f"https://youtube.com/shorts/{video_id}"
    try:
        rel_video = str(video_path.resolve().relative_to(ROOT_DIR))
    except ValueError:
        rel_video = str(video_path)

    state.setdefault("youtube", {}).setdefault(args.date, []).append(
        {
            "slot": args.slot,
            "video_id": video_id,
            "url": url,
            "privacy": args.privacy,
            "title": metadata["snippet"]["title"],
            "file": rel_video,
            "uploaded_at": datetime.now(MADRID_TZ).isoformat(),
        }
    )
    save_state(state)
    print(f"OK YouTube Short subido ({args.privacy}): {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
