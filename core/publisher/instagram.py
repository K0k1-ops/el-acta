from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
CONTENT_DIR = ROOT_DIR / "content"
STATE_PATH = ROOT_DIR / "state" / "published.json"
MADRID_TZ = ZoneInfo("Europe/Madrid")

VALID_SLOTS = ("daily", "lupa", "previa")
MAX_CAPTION_LEN = 2200
DEFAULT_GRAPH_BASE = "https://graph.instagram.com"
HASHTAGS = "#NBA #Baloncesto #ElActa"


def _sanitize(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


def _clean_single_line(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _format_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _site_base() -> str:
    return os.environ.get("PUBLIC_SITE_URL", "").strip().rstrip("/")


def _api_base() -> str:
    base = os.environ.get("IG_GRAPH_BASE", DEFAULT_GRAPH_BASE).strip().rstrip("/")
    if not base.startswith("https://"):
        raise ValueError(f"IG_GRAPH_BASE debe empezar por https:// (actual: {base})")
    ver = os.environ.get("IG_API_VERSION", "").strip().strip("/")
    return f"{base}/{ver}" if ver else base


def _default_video_relpath(slot: str, target_date: str) -> str:
    if slot == "daily":
        return f"/nba/{target_date}/social/reel_9x16.mp4"
    if slot == "lupa":
        return f"/nba/{target_date}/lupa/lupa_9x16.mp4"
    return f"/nba/previa/{target_date}/previa_9x16.mp4"


def _finalize_caption(body: str, web_url: str | None) -> str:
    clean_body = str(body or "").strip()
    parts = [clean_body]
    if web_url:
        parts.append(web_url.strip())
    parts.append(HASHTAGS)
    full = "\n\n".join(p for p in parts if p)
    if len(full) <= MAX_CAPTION_LEN:
        return full

    tail = "\n\n".join(p for p in (web_url, HASHTAGS) if p)
    budget = MAX_CAPTION_LEN - len(tail) - 3
    if budget <= 0:
        return full[:MAX_CAPTION_LEN].rstrip()
    return clean_body[:budget].rstrip() + "…\n\n" + tail


def build_caption_from_daily(edition_path: Path, target_date: str) -> str:
    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    slate_date = str(edition.get("slate_date") or target_date)
    date_es = _format_date_es(slate_date)
    games = [g for g in (edition.get("games") or []) if isinstance(g, dict)]
    mvp = edition.get("mvp") if isinstance(edition.get("mvp"), dict) else {}
    anomalies = [str(a).strip() for a in (edition.get("anomalies") or []) if str(a).strip()]

    lines = [
        "EL ACTA · RESUMEN DIARIO NBA",
        f"Jornada {date_es} · {len(games)} partidos",
    ]

    mvp_full = _clean_single_line(mvp.get("name") or mvp.get("short_name") or "")
    if mvp_full:
        team = _clean_single_line(mvp.get("team") or "")
        opp = _clean_single_line(mvp.get("opp") or "")
        score_line = _clean_single_line(mvp.get("score_line") or "")
        match_info = f"{team} vs {opp}" if (team and opp) else team
        if score_line:
            match_info = f"{match_info}, {score_line}".strip(", ")
        stats = []
        for field, label in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST")):
            if mvp.get(field) is not None:
                stats.append(f"{mvp[field]} {label}")
        if mvp.get("fg"):
            stats.append(f"{mvp['fg']} TC")
        if mvp.get("tp"):
            stats.append(f"{mvp['tp']} 3P")
        head = f"MVP: {mvp_full}" + (f" ({match_info})" if match_info else "")
        if stats:
            head += " · " + " · ".join(stats)
        lines.extend(["", head])

    if games:
        lines.extend(["", "Marcadores finales:"])
        for g in games:
            lines.append(
                f"- {g.get('away', '')} {g.get('away_score', '')}-{g.get('home_score', '')} {g.get('home', '')}"
            )

    if anomalies:
        lines.extend(["", "Destacados:"])
        for item in anomalies[:3]:
            lines.append(f"- {item}")

    base = _site_base()
    web_url = f"Edición completa: {base}/nba/{slate_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)


def build_caption_from_lupa(text_path: Path, target_date: str) -> str:
    raw = text_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {text_path}")
    base = _site_base()
    web_url = f"La lupa completa: {base}/nba/{target_date}/lupa/index.html" if base else None
    return _finalize_caption(raw, web_url)


def build_caption_from_previa(text_path: Path, target_date: str) -> str:
    raw = text_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {text_path}")
    base = _site_base()
    web_url = f"La previa completa: {base}/nba/previa/{target_date}/index.html" if base else None
    return _finalize_caption(raw, web_url)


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
    entries = state.get("instagram", {}).get(target_date, [])
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("slot") == slot and entry.get("media_id"):
            return entry
    return None


def _safe_error_detail(resp: requests.Response, token: str) -> str:
    try:
        data = resp.json()
    except ValueError:
        return _sanitize(resp.text[:300].strip() or "sin detalle", token)
    err = data.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("error_user_msg") or "").strip()
        code = err.get("code")
        subcode = err.get("error_subcode")
        extra = f" (code={code}" + (f", subcode={subcode}" if subcode else "") + ")" if code else ""
        return _sanitize((msg + extra).strip() or "error sin mensaje", token)
    return _sanitize(str(err or data)[:300], token)


def check_public_video_url(
    video_url: str, retries: int = 1, delay_s: float = 10.0
) -> dict[str, Any]:
    if not video_url.startswith("https://"):
        raise ValueError(f"Instagram requiere video_url HTTPS (actual: {video_url})")
    last: dict[str, Any] = {
        "ok": False,
        "status": 0,
        "content_type": "",
        "content_length": "",
    }
    attempts = max(1, retries)
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.head(video_url, allow_redirects=True, timeout=15)
            try:
                if resp.status_code == 405:
                    resp.close()
                    resp = requests.get(
                        video_url,
                        headers={"Range": "bytes=0-1"},
                        stream=True,
                        allow_redirects=True,
                        timeout=15,
                    )
                last = {
                    "ok": resp.status_code in (200, 206),
                    "status": resp.status_code,
                    "content_type": resp.headers.get("Content-Type", ""),
                    "content_length": resp.headers.get("Content-Length", ""),
                }
            finally:
                resp.close()
        except requests.RequestException as exc:
            last = {
                "ok": False,
                "status": 0,
                "content_type": "",
                "content_length": "",
                "error": str(exc),
            }
        if last["ok"]:
            return last
        retryable = last["status"] in (0, 404, 408, 425, 429) or last["status"] >= 500
        if attempt < attempts and retryable:
            print(
                f"MP4 aún no disponible (intento {attempt}/{attempts}, HTTP {last['status']}); "
                f"reintentando en {int(delay_s)}s..."
            )
            time.sleep(delay_s)
            continue
        break
    return last


def resolve_ig_user_id(api_base: str, token: str, explicit_id: str) -> str:
    if explicit_id:
        return explicit_id
    try:
        resp = requests.get(
            f"{api_base}/me",
            params={"fields": "user_id,id,username", "access_token": token},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Error de red consultando /me: {_sanitize(str(exc), token)}") from None
    if resp.status_code != 200:
        raise RuntimeError(
            f"Consulta /me falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    data = resp.json()
    ig_id = str(data.get("user_id") or data.get("id") or "").strip()
    if not ig_id:
        raise RuntimeError("La respuesta de /me no incluyó user_id ni id.")
    return ig_id


def create_reel_container(
    api_base: str, ig_user_id: str, token: str, video_url: str, caption: str
) -> str:
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media",
            data={
                "media_type": "REELS",
                "video_url": video_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": token,
            },
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red creando contenedor Reel: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Creación de contenedor falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    creation_id = str(resp.json().get("id") or "").strip()
    if not creation_id:
        raise RuntimeError("Instagram no devolvió id del contenedor de vídeo.")
    return creation_id


def wait_for_container(
    api_base: str, creation_id: str, token: str, max_wait_s: int = 180, poll_s: int = 5
) -> None:
    deadline = time.monotonic() + max_wait_s
    last_status = ""
    while time.monotonic() < deadline:
        try:
            resp = requests.get(
                f"{api_base}/{creation_id}",
                params={"fields": "status_code,status", "access_token": token},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Error de red consultando estado del contenedor: {_sanitize(str(exc), token)}"
            ) from None
        if resp.status_code != 200:
            raise RuntimeError(
                f"Estado del contenedor falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
            )
        data = resp.json()
        code = str(data.get("status_code") or "").upper()
        last_status = str(data.get("status") or code)
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram rechazó el procesamiento del vídeo ({code}): {last_status}")
        time.sleep(poll_s)
    raise RuntimeError(
        f"Tiempo agotado esperando a que Instagram procese el vídeo (último estado: {last_status})."
    )


def publish_container(
    api_base: str, ig_user_id: str, creation_id: str, token: str
) -> str:
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media_publish",
            data={
                "creation_id": creation_id,
                "access_token": token,
            },
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red publicando Reel: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"media_publish falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    media_id = str(resp.json().get("id") or "").strip()
    if not media_id:
        raise RuntimeError("media_publish no devolvió media_id.")
    return media_id


def fetch_permalink(api_base: str, media_id: str, token: str) -> str:
    try:
        resp = requests.get(
            f"{api_base}/{media_id}",
            params={"fields": "permalink", "access_token": token},
            timeout=20,
        )
        if resp.status_code == 200:
            return str(resp.json().get("permalink") or "").strip()
    except requests.RequestException:
        pass
    return ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Publica los vídeos 9:16 de El Acta (daily, lupa o previa) en Instagram Reels."
    )
    parser.add_argument("--date", required=True, help="Fecha NBA YYYY-MM-DD")
    parser.add_argument(
        "--slot",
        choices=VALID_SLOTS,
        default="daily",
        help="Slot editorial: daily (07:45), lupa (13:00) o previa (19:00)",
    )
    parser.add_argument("--video-url", help="URL pública HTTPS alternativa al MP4")
    parser.add_argument(
        "--force", action="store_true", help="Publicar aunque ya figure en state/published.json"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Validar caption, archivo local y URL sin publicar"
    )
    parser.add_argument(
        "--check-url", action="store_true", help="Comprobar HTTP HEAD de la URL pública también en dry-run"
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
    previa_dir = CONTENT_DIR / "nba" / "_previews" / args.date

    if args.slot == "daily":
        local_video = day_dir / "social" / "reel_9x16.mp4"
        edition_path = day_dir / "edition.json"
        if not edition_path.exists():
            print(f"ERROR: no existe {edition_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_daily(edition_path, args.date)
    elif args.slot == "lupa":
        local_video = day_dir / "lupa" / "lupa_9x16.mp4"
        text_path = day_dir / "lupa" / "lupa.txt"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_lupa(text_path, args.date)
    else:
        previa_json = previa_dir / "previa.json"
        if previa_json.exists():
            pdata = json.loads(previa_json.read_text(encoding="utf-8"))
            if int(pdata.get("games_count", len(pdata.get("games") or []))) == 0:
                print(f"SKIP: Instagram (previa/{args.date}) sin partidos programados.")
                return 0
        local_video = previa_dir / "previa_9x16.mp4"
        text_path = previa_dir / "previa.txt"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_previa(text_path, args.date)

    if not args.video_url and not local_video.exists():
        print(f"ERROR: no existe el vídeo local {local_video}", file=sys.stderr)
        return 1

    base = _site_base()
    video_url = (args.video_url or "").strip() or (
        f"{base}{_default_video_relpath(args.slot, args.date)}" if base else ""
    )

    state = load_state()
    existing = find_existing_upload(state, args.date, args.slot)
    if existing and not args.force and not args.dry_run:
        print(
            f"SKIP: Instagram ({args.date}/{args.slot}) ya publicado -> "
            f"{existing.get('permalink') or existing.get('media_id')}"
        )
        return 0

    env_status = {
        "IG_ACCESS_TOKEN": bool(os.environ.get("IG_ACCESS_TOKEN", "").strip()),
        "IG_USER_ID": bool(os.environ.get("IG_USER_ID", "").strip()),
        "PUBLIC_SITE_URL": bool(base),
    }

    if args.dry_run:
        print(f"DRY-RUN OK · {args.date}/{args.slot}")
        if local_video.exists():
            print(f"Vídeo local: {local_video} ({local_video.stat().st_size / (1024 * 1024):.2f} MB)")
        print(f"API base: {_api_base()}")
        print(f"URL pública vídeo: {video_url or '(falta PUBLIC_SITE_URL)'}")
        if video_url and args.check_url:
            probe = check_public_video_url(video_url)
            print(f"Sondeo URL pública: {probe}")
        print(f"Ya publicado en state: {'sí' if existing else 'no'}")
        print(f"Variables presentes en entorno: {env_status}")
        print(f"Caption ({len(caption)}/{MAX_CAPTION_LEN} chars):\n---\n{caption}\n---")
        return 0

    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not token:
        print("ERROR: falta variable de entorno IG_ACCESS_TOKEN", file=sys.stderr)
        return 1
    if not video_url:
        print("ERROR: falta PUBLIC_SITE_URL o --video-url para Instagram Reels", file=sys.stderr)
        return 1

    try:
        probe = check_public_video_url(video_url, retries=10, delay_s=10.0)
        if not probe["ok"]:
            raise RuntimeError(
                f"La URL pública del MP4 no está disponible (HTTP {probe['status']}): {video_url}"
            )
        api_base = _api_base()
        ig_user_id = resolve_ig_user_id(
            api_base, token, os.environ.get("IG_USER_ID", "").strip()
        )
        creation_id = create_reel_container(api_base, ig_user_id, token, video_url, caption)
        print(f"Contenedor Reel creado: {creation_id}. Esperando procesamiento...")
        wait_for_container(api_base, creation_id, token)
        media_id = publish_container(api_base, ig_user_id, creation_id, token)
        permalink = fetch_permalink(api_base, media_id, token)
    except Exception as exc:
        print(f"ERROR Instagram ({args.date}/{args.slot}): {_sanitize(str(exc), token)}", file=sys.stderr)
        return 1

    state.setdefault("instagram", {}).setdefault(args.date, []).append(
        {
            "slot": args.slot,
            "media_id": media_id,
            "creation_id": creation_id,
            "permalink": permalink,
            "video_url": video_url,
            "uploaded_at": datetime.now(MADRID_TZ).isoformat(),
        }
    )
    save_state(state)
    print(f"OK Instagram Reel publicado ({args.slot}): {permalink or media_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
