from __future__ import annotations

import argparse
import io
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from PIL import Image

from core.config import ROOT
from sports.nba.oficial import (
    ESPN_HEADSHOT_URL,
    HEADERS,
    _lookup_espn_nba_athlete,
    _norm_tri,
    _slug,
)

LIBRARY_DIR = ROOT / "sports" / "nba" / "media" / "locked"
MANIFEST_PATH = LIBRARY_DIR / "manifest.json"
NBA_HEADSHOT_URL = "https://cdn.nba.com/headshots/nba/latest/1040x760/{pid}.png"
ALLOWED_HOSTS = {"a.espncdn.com", "cdn.nba.com", "site.api.espn.com"}
RESAMPLE_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean_team(raw: str) -> str:
    tri = (_norm_tri(raw or "") or "").upper()
    tri = re.sub(r"[^A-Z0-9]", "", tri)
    return tri if len(tri) in (2, 3) else "UNK"


def _clean_digits(val: Any) -> str:
    s = str(val or "").strip()
    return s if s.isdigit() else ""


def _host_allowed(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in ALLOWED_HOSTS


def _file_stem(espn_id: str, nba_id: str, name_slug: str) -> str:
    if espn_id:
        return f"espn_{espn_id}"
    if nba_id:
        return f"nba_{nba_id}"
    return f"name_{name_slug or 'unknown'}"


def _optimize_png(raw: bytes, max_w: int = 560, max_h: int = 760) -> bytes | None:
    if len(raw) < 1500:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.width < 100 or im.height < 100:
                return None
            rgba = im.convert("RGBA")
            if rgba.width > max_w or rgba.height > max_h:
                rgba.thumbnail((max_w, max_h), RESAMPLE_LANCZOS)
            buf = io.BytesIO()
            rgba.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception:
        return None


def _download_png(url: str, session: requests.Session, max_w: int = 560) -> bytes | None:
    if not _host_allowed(url):
        return None
    try:
        r = session.get(url, timeout=15)
        if r.status_code != 200:
            return None
        return _optimize_png(r.content, max_w=max_w)
    except Exception:
        return None


def load_manifest(path: Path = MANIFEST_PATH) -> dict[str, Any]:
    if not path.is_file():
        return {"version": 1, "updated_at_utc": "", "players": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("players"), dict):
        data["players"] = {}
    return data


def save_manifest(data: dict[str, Any], path: Path = MANIFEST_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data["version"] = 1
    data["updated_at_utc"] = _utc_now()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _find_entry_key(
    players: dict[str, dict[str, Any]],
    espn_id: str,
    nba_id: str,
    name_slug: str,
) -> str | None:
    if espn_id:
        for k, v in players.items():
            if str(v.get("espn_id") or "") == espn_id:
                return k
    if nba_id:
        for k, v in players.items():
            if str(v.get("nba_person_id") or "") == nba_id:
                return k
    if name_slug:
        for k, v in players.items():
            if str(v.get("name_slug") or "") != name_slug:
                continue
            e_old = str(v.get("espn_id") or "")
            n_old = str(v.get("nba_person_id") or "")
            if (espn_id and e_old and e_old != espn_id) or (nba_id and n_old and n_old != nba_id):
                continue
            return k
    return None


def _abs_from_rel(rel: str) -> Path:
    return (ROOT / rel).resolve()


def _rel_from_abs(path: Path) -> str:
    return path.resolve().relative_to(ROOT.resolve()).as_posix()


def resolve_player_photo(
    name: str,
    team: str = "",
    espn_id: Any = "",
    nba_person_id: Any = "",
    allow_network: bool = True,
    session: requests.Session | None = None,
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, Any]:
    clean_name = " ".join(str(name or "").split())
    n_slug = _slug(clean_name)
    tri = _clean_team(team)
    eid = _clean_digits(espn_id)
    nid = _clean_digits(nba_person_id)

    data = load_manifest(manifest_path)
    players = data["players"]
    key = _find_entry_key(players, eid, nid, n_slug)
    entry = players.get(key) if key else None
    dirty = False

    if entry is not None:
        if eid and not entry.get("espn_id"):
            entry["espn_id"] = eid
            dirty = True
        if nid and not entry.get("nba_person_id"):
            entry["nba_person_id"] = nid
            dirty = True
        eid = eid or str(entry.get("espn_id") or "")
        nid = nid or str(entry.get("nba_person_id") or "")
        old_team = _clean_team(str(entry.get("team") or ""))
        rel = str(entry.get("file") or "")
        fp = _abs_from_rel(rel) if rel else Path()
        team_same = (tri == "UNK") or (old_team == tri)

        if team_same and rel and fp.is_file():
            if dirty:
                save_manifest(data, manifest_path)
            return {
                "status": "cached",
                "player_key": key,
                "path": fp,
                "rel_path": rel,
                "team": old_team,
                "source": entry.get("source", "auto"),
                "locked": bool(entry.get("locked", True)),
                "team_changed": False,
                "needs_review": bool(entry.get("needs_review", False)),
            }

        if not allow_network:
            if dirty:
                save_manifest(data, manifest_path)
            return {
                "status": "missing_offline",
                "player_key": key,
                "path": None,
                "rel_path": "",
                "team": tri if tri != "UNK" else old_team,
                "source": entry.get("source", ""),
                "locked": bool(entry.get("locked", False)),
                "team_changed": not team_same and old_team != "UNK",
                "needs_review": True,
            }

    if not allow_network:
        return {
            "status": "missing_offline",
            "player_key": "",
            "path": None,
            "rel_path": "",
            "team": tri,
            "source": "",
            "locked": False,
            "team_changed": False,
            "needs_review": False,
        }

    own_sess = session is None
    sess = session or requests.Session()
    if own_sess:
        sess.headers.update(HEADERS)

    try:
        if not eid and clean_name:
            hit = _lookup_espn_nba_athlete(clean_name, sess)
            if hit and hit.get("espn_id"):
                eid = _clean_digits(hit["espn_id"])

        png_bytes: bytes | None = None
        src_used = ""
        if eid:
            png_bytes = _download_png(ESPN_HEADSHOT_URL.format(aid=eid), sess)
            if png_bytes:
                src_used = "espn_cutout"
        if png_bytes is None and nid:
            png_bytes = _download_png(NBA_HEADSHOT_URL.format(pid=nid), sess)
            if png_bytes:
                src_used = "nba_cdn"

        if png_bytes is None:
            if dirty:
                save_manifest(data, manifest_path)
            return {
                "status": "not_found",
                "player_key": key or "",
                "path": None,
                "rel_path": "",
                "team": tri,
                "source": "",
                "locked": False,
                "team_changed": False,
                "needs_review": False,
            }

        target_team = tri if tri != "UNK" else (_clean_team(entry.get("team", "")) if entry else "UNK")
        team_changed = bool(entry and _clean_team(entry.get("team", "")) not in ("UNK", target_team))
        stem = _file_stem(eid, nid, n_slug)
        out_path = LIBRARY_DIR / target_team / f"{stem}.png"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(png_bytes)
        new_rel = _rel_from_abs(out_path)

        new_key = key or (f"espn:{eid}" if eid else (f"nba:{nid}" if nid else f"name:{n_slug}"))
        history = list(entry.get("previous") or []) if entry else []
        if team_changed and entry:
            history.append({
                "team": entry.get("team", ""),
                "file": entry.get("file", ""),
                "source": entry.get("source", ""),
                "replaced_at_utc": _utc_now(),
            })

        players[new_key] = {
            "name": clean_name or (entry.get("name", "") if entry else ""),
            "name_slug": n_slug or (entry.get("name_slug", "") if entry else ""),
            "team": target_team,
            "espn_id": eid,
            "nba_person_id": nid,
            "file": new_rel,
            "source": src_used,
            "locked": True,
            "needs_review": team_changed,
            "updated_at_utc": _utc_now(),
            "previous": history,
        }
        save_manifest(data, manifest_path)
        return {
            "status": "team_changed_refetched" if team_changed else "fetched",
            "player_key": new_key,
            "path": out_path,
            "rel_path": new_rel,
            "team": target_team,
            "source": src_used,
            "locked": True,
            "team_changed": team_changed,
            "needs_review": team_changed,
        }
    finally:
        if own_sess:
            sess.close()


def lock_manual_photo(
    name: str,
    team: str,
    src_file: Path,
    espn_id: Any = "",
    nba_person_id: Any = "",
    manifest_path: Path = MANIFEST_PATH,
) -> dict[str, Any]:
    if not src_file.is_file():
        raise FileNotFoundError(f"No existe el archivo: {src_file}")
    png_bytes = _optimize_png(src_file.read_bytes(), max_w=720, max_h=960)
    if png_bytes is None:
        raise ValueError(f"Imagen no válida o demasiado pequeña: {src_file}")

    clean_name = " ".join(str(name or "").split())
    n_slug = _slug(clean_name)
    tri = _clean_team(team)
    eid = _clean_digits(espn_id)
    nid = _clean_digits(nba_person_id)

    data = load_manifest(manifest_path)
    players = data["players"]
    key = _find_entry_key(players, eid, nid, n_slug)
    old = players.get(key) if key else None
    eid = eid or (str(old.get("espn_id") or "") if old else "")
    nid = nid or (str(old.get("nba_person_id") or "") if old else "")
    stem = _file_stem(eid, nid, n_slug)
    out_path = LIBRARY_DIR / tri / f"{stem}_manual.png"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(png_bytes)

    new_key = key or (f"espn:{eid}" if eid else (f"nba:{nid}" if nid else f"name:{n_slug}"))
    history = list(old.get("previous") or []) if old else []
    if old and old.get("file") and old.get("file") != _rel_from_abs(out_path):
        history.append({
            "team": old.get("team", ""),
            "file": old.get("file", ""),
            "source": old.get("source", ""),
            "replaced_at_utc": _utc_now(),
        })

    players[new_key] = {
        "name": clean_name,
        "name_slug": n_slug,
        "team": tri,
        "espn_id": eid,
        "nba_person_id": nid,
        "file": _rel_from_abs(out_path),
        "source": "manual",
        "locked": True,
        "needs_review": False,
        "updated_at_utc": _utc_now(),
        "previous": history,
    }
    save_manifest(data, manifest_path)
    return {"status": "locked_manual", "player_key": new_key, "file": _rel_from_abs(out_path), "team": tri}


def main() -> int:
    ap = argparse.ArgumentParser(description="Biblioteca fija de fotos jugador + equipo (El Acta)")
    ap.add_argument("--list", action="store_true", help="Listar resumen de fotos fijas")
    ap.add_argument("--lock-manual", action="store_true", help="Fijar una foto manual para un jugador y equipo")
    ap.add_argument("--name", default="")
    ap.add_argument("--team", default="")
    ap.add_argument("--file", default="")
    ap.add_argument("--espn-id", default="")
    ap.add_argument("--nba-id", default="")
    args = ap.parse_args()

    if args.lock_manual:
        if not (args.name and args.team and args.file):
            print("ERROR: --lock-manual requiere --name, --team y --file", file=sys.stderr)
            return 2
        res = lock_manual_photo(args.name, args.team, Path(args.file), args.espn_id, args.nba_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    data = load_manifest()
    players = data["players"]
    manual_cnt = sum(1 for v in players.values() if v.get("source") == "manual")
    review_cnt = sum(1 for v in players.values() if v.get("needs_review"))
    print(json.dumps({
        "total": len(players),
        "manual": manual_cnt,
        "auto": len(players) - manual_cnt,
        "needs_review": review_cnt,
        "manifest": str(MANIFEST_PATH),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
