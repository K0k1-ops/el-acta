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

VALID_SLOTS = ("daily", "lupa", "previa", "balance", "mapa")
VALID_PRIVACY = ("private", "unlisted", "public")
MAX_TITLE_LEN = 100
MAX_DESC_BYTES = 4900
HASHTAGS = "#NBA #Baloncesto #ElActa #Shorts"


def _clean_single_line(text: str) -> str:
    text = str(text or "").replace("<", "").replace(">", "")
    return re.sub(r"\s+", " ", text).strip()


def _clean_tag(tag: str) -> str:
    return _clean_single_line(tag).replace(",", "")[:60].strip()


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def _format_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _build_title(core_title: str, suffixes: tuple[str, ...]) -> str:
    core_title = _clean_single_line(core_title)
    for suffix in suffixes:
        if len(core_title) + len(suffix) <= MAX_TITLE_LEN:
            return core_title + suffix

    suffix = "… #Shorts"
    limit = MAX_TITLE_LEN - len(suffix)
    cut = core_title[:limit]
    if " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip(" ,;:·-") + suffix


def _finalize_description(body: str, web_url: str | None) -> str:
    clean_body = str(body or "").replace("<", "").replace(">", "").strip()
    parts = [clean_body]
    if web_url:
        parts.append(web_url.replace("<", "").replace(">", "").strip())
    parts.append(HASHTAGS)
    full = "\n\n".join(p for p in parts if p)
    if len(full.encode("utf-8")) <= MAX_DESC_BYTES:
        return full

    tail_parts = [p for p in (web_url, HASHTAGS) if p]
    tail = "\n\n" + "\n\n".join(tail_parts)
    budget = MAX_DESC_BYTES - len(tail.encode("utf-8"))
    return _truncate_utf8(clean_body, budget) + tail


def _make_metadata(
    title: str, description: str, tags: list[str], privacy: str
) -> dict[str, Any]:
    clean_tags: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        t = _clean_tag(raw)
        if t and t.lower() not in seen:
            seen.add(t.lower())
            clean_tags.append(t)

    return {
        "snippet": {
            "title": title,
            "description": description,
            "tags": clean_tags,
            "categoryId": "17",
            "defaultLanguage": "es",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }


def _site_base() -> str:
    return os.environ.get("PUBLIC_SITE_URL", "").strip().rstrip("/")


def build_metadata_from_daily(
    edition_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    slate_date = str(edition.get("slate_date") or target_date)
    date_es = _format_date_es(slate_date)
    games = [g for g in (edition.get("games") or []) if isinstance(g, dict)]
    mvp = edition.get("mvp") if isinstance(edition.get("mvp"), dict) else {}
    anomalies = [str(a).strip() for a in (edition.get("anomalies") or []) if str(a).strip()]

    mvp_short = _clean_single_line(mvp.get("short_name") or mvp.get("name") or "")
    mvp_full = _clean_single_line(mvp.get("name") or "")
    mvp_pts = mvp.get("pts")

    if mvp_short and mvp_pts is not None:
        core_title = f"Resumen NBA {date_es}: MVP {mvp_short} ({mvp_pts} PTS)"
    else:
        core_title = f"Resumen NBA {date_es}: {len(games)} partidos"

    title = _build_title(
        core_title,
        (" | El Acta #Shorts", " #Shorts"),
    )

    lines = [
        "EL ACTA · RESUMEN DIARIO NBA",
        f"Jornada {date_es} · {len(games)} partidos",
    ]

    if mvp_full or mvp_short:
        who = mvp_full or mvp_short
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
        head = f"MVP: {who}" + (f" ({match_info})" if match_info else "")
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
    description = _finalize_description("\n".join(lines), web_url)

    tags = ["NBA", "Baloncesto", "El Acta", "Resumen NBA", "Shorts"]
    if mvp_full and len(mvp_full) <= 40:
        tags.insert(2, mvp_full)

    return _make_metadata(title, description, tags, privacy)


def build_metadata_from_lupa(
    lupa_path: Path, lupa_json_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    raw = lupa_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {lupa_path}")

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    lupa_data: dict[str, Any] = {}
    if lupa_json_path.exists():
        lupa_data = json.loads(lupa_json_path.read_text(encoding="utf-8"))

    player = _clean_single_line(lupa_data.get("title") or "")
    if not player and len(lines) >= 2 and "·" in lines[1]:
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

    title = _build_title(
        core_title,
        (" | La lupa · El Acta #Shorts", " | El Acta #Shorts", " #Shorts"),
    )

    base = _site_base()
    web_url = f"La lupa completa: {base}/nba/{target_date}/lupa/index.html" if base else None
    description = _finalize_description(raw, web_url)

    tags = ["NBA", "Baloncesto", "El Acta", "La lupa", "Shorts"]
    if player and len(player) <= 40:
        tags.insert(2, player)

    return _make_metadata(title, description, tags, privacy)


def build_metadata_from_previa(
    previa_path: Path, previa_json_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    raw = previa_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {previa_path}")

    data: dict[str, Any] = {}
    if previa_json_path.exists():
        data = json.loads(previa_json_path.read_text(encoding="utf-8"))

    display_date = _clean_single_line(data.get("display_date_es") or _format_date_es(target_date))
    games_count = data.get("games_count")
    if games_count is None:
        games_count = len(data.get("games") or [])
    featured = data.get("featured") if isinstance(data.get("featured"), dict) else {}
    away = _clean_single_line(featured.get("away") or "")
    home = _clean_single_line(featured.get("home") or "")
    tipoff = _clean_single_line(featured.get("tipoff_cet") or "")

    cnt_txt = f"{games_count} partido" if games_count == 1 else f"{games_count} partidos"
    if away and home:
        duel = f"{away} @ {home}" + (f" · {tipoff}" if tipoff else "")
        core_title = f"Previa NBA {display_date} ({cnt_txt}): {duel}"
    else:
        core_title = f"Previa NBA {display_date} ({cnt_txt})"

    title = _build_title(
        core_title,
        (" | El Acta #Shorts", " #Shorts"),
    )

    base = _site_base()
    web_url = f"La previa completa: {base}/nba/previa/{target_date}/index.html" if base else None
    description = _finalize_description(raw, web_url)

    tags = ["NBA", "Baloncesto", "El Acta", "La previa", "Shorts"]
    for key in ("away_name", "home_name"):
        val = _clean_single_line(featured.get(key) or "")
        if val and len(val) <= 30:
            tags.append(val)

    return _make_metadata(title, description, tags, privacy)



def build_metadata_from_balance(
    balance_txt_path: Path, balance_json_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    raw = balance_txt_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {balance_txt_path}")

    data: dict[str, Any] = {}
    if balance_json_path.exists():
        data = json.loads(balance_json_path.read_text(encoding="utf-8"))

    rng = _clean_single_line(data.get("display_range_es") or _format_date_es(target_date))
    games_count = int(data.get("games_count") or 0)
    core_title = f"Balance NBA {rng} ({games_count} partidos)"
    title = _build_title(core_title, (" | El Acta #Shorts", " #Shorts"))

    base = _site_base()
    web_url = f"Balance completo: {base}/nba/balance/{target_date}/index.html" if base else None
    description = _finalize_description(raw, web_url)

    tags = ["NBA", "Baloncesto", "El Acta", "Balance semanal", "Shorts"]
    hero = data.get("hero_performance") if isinstance(data.get("hero_performance"), dict) else {}
    hname = _clean_single_line(hero.get("name") or "")
    if hname and len(hname) <= 30:
        tags.append(hname)
    return _make_metadata(title, description, tags, privacy)



def build_metadata_from_mapa(
    mapa_txt_path: Path, mapa_json_path: Path, target_date: str, privacy: str
) -> dict[str, Any]:
    raw = mapa_txt_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {mapa_txt_path}")

    data: dict[str, Any] = {}
    if mapa_json_path.exists():
        data = json.loads(mapa_json_path.read_text(encoding="utf-8"))

    dlabel = _clean_single_line(data.get("display_date_es") or _format_date_es(target_date))
    core_title = f"El Mapa NBA {dlabel}: ataque vs defensa"
    title = _build_title(core_title, (" | El Acta #Shorts", " #Shorts"))

    base = _site_base()
    web_url = f"Mapa completo (30 equipos): {base}/nba/mapa/{target_date}/index.html" if base else None
    description = _finalize_description(raw, web_url)

    tags = ["NBA", "Baloncesto", "El Acta", "El Mapa NBA", "Clasificación NBA", "Shorts"]
    return _make_metadata(title, description, tags, privacy)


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
        description="Publica los vídeos 9:16 de El Acta (daily, lupa o previa) en YouTube Shorts."
    )
    parser.add_argument("--date", required=True, help="Fecha NBA YYYY-MM-DD")
    parser.add_argument(
        "--slot",
        choices=VALID_SLOTS,
        default="daily",
        help="Slot editorial: daily (07:45), lupa (13:00) o previa (19:00)",
    )
    parser.add_argument(
        "--privacy",
        choices=VALID_PRIVACY,
        default=default_privacy if default_privacy in VALID_PRIVACY else "private",
        help="Privacidad del vídeo (def: YT_PRIVACY o private)",
    )
    parser.add_argument("--video-path", type=Path, help="Ruta alternativa al MP4")
    parser.add_argument("--text-path", type=Path, help="Ruta alternativa a lupa.txt o previa.txt")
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
    previa_dir = CONTENT_DIR / "nba" / "_previews" / args.date

    if args.slot == "daily":
        video_path = args.video_path or (day_dir / "social" / "reel_9x16.mp4")
        edition_path = day_dir / "edition.json"
        if not edition_path.exists():
            print(f"ERROR: no existe {edition_path}", file=sys.stderr)
            return 1
        meta_builder = lambda: build_metadata_from_daily(edition_path, args.date, args.privacy)
    elif args.slot == "lupa":
        video_path = args.video_path or (day_dir / "lupa" / "lupa_9x16.mp4")
        text_path = args.text_path or (day_dir / "lupa" / "lupa.txt")
        lupa_json_path = day_dir / "lupa" / "lupa.json"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        meta_builder = lambda: build_metadata_from_lupa(text_path, lupa_json_path, args.date, args.privacy)
    elif args.slot == "balance":
        weekly_dir = CONTENT_DIR / "nba" / "_weekly" / args.date
        video_path = args.video_path or (weekly_dir / "balance_9x16.mp4")
        text_path = args.text_path or (weekly_dir / "balance.txt")
        balance_json_path = weekly_dir / "balance.json"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        meta_builder = lambda: build_metadata_from_balance(text_path, balance_json_path, args.date, args.privacy)
    elif args.slot == "mapa":
        mapa_dir = CONTENT_DIR / "nba" / "_mapa" / args.date
        video_path = args.video_path or (mapa_dir / "mapa_9x16.mp4")
        text_path = args.text_path or (mapa_dir / "mapa.txt")
        mapa_json_path = mapa_dir / "mapa.json"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        meta_builder = lambda: build_metadata_from_mapa(text_path, mapa_json_path, args.date, args.privacy)
    else:
        previa_json_path = previa_dir / "previa.json"
        if previa_json_path.exists():
            pdata = json.loads(previa_json_path.read_text(encoding="utf-8"))
            if int(pdata.get("games_count", len(pdata.get("games") or []))) == 0:
                print(f"SKIP: YouTube (previa/{args.date}) sin partidos programados.")
                return 0
        video_path = args.video_path or (previa_dir / "previa_9x16.mp4")
        text_path = args.text_path or (previa_dir / "previa.txt")
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        meta_builder = lambda: build_metadata_from_previa(text_path, previa_json_path, args.date, args.privacy)

    if not video_path.exists():
        print(f"ERROR: no existe el vídeo {video_path}", file=sys.stderr)
        return 1

    state = load_state()
    existing = find_existing_upload(state, args.date, args.slot)
    if existing and not args.force and not args.dry_run:
        print(
            f"SKIP: YouTube ({args.date}/{args.slot}) ya subido -> "
            f"{existing.get('url') or existing.get('video_id')}"
        )
        return 0

    metadata = meta_builder()
    size_mb = video_path.stat().st_size / (1024 * 1024)

    env_status = {
        name: bool(os.environ.get(name, "").strip())
        for name in ("YT_CLIENT_ID", "YT_CLIENT_SECRET", "YT_REFRESH_TOKEN")
    }

    if args.dry_run:
        print(f"DRY-RUN OK · {args.date}/{args.slot}")
        print(f"Vídeo: {video_path} ({size_mb:.2f} MB)")
        print(f"Título ({len(metadata['snippet']['title'])}/100 chars): {metadata['snippet']['title']}")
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
    print(f"OK YouTube Short subido ({args.slot}, {args.privacy}): {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
