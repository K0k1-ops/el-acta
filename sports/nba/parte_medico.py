from __future__ import annotations

import argparse
import concurrent.futures
import json
import re
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import requests

from core.config import CONTENT_DIR, ROOT
from core.linter_es import lint_text
from sports.nba.oficial import (
    HEADERS,
    TEAM_NAME_TO_TRICODE,
    _download_espn_headshot,
    _fetch_athlete_stats_score,
    _fmt_date_es,
    _lookup_espn_nba_athlete,
    _norm_tri,
    _slug,
)

STATE_PATH = ROOT / "state" / "parte_medico_seen.json"
ESPN_INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/injuries"
ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={ymd}"
ALLOWED_HOSTS = {"site.api.espn.com", "site.web.api.espn.com", "a.espncdn.com"}
NY_TZ = ZoneInfo("America/New_York")
ES_TZ = ZoneInfo("Europe/Madrid")

STATUS_MAP: dict[str, tuple[str, str, int]] = {
    "out": ("BAJA", "out", 1),
    "suspended": ("SANCIÓN", "suspended", 1),
    "suspension": ("SANCIÓN", "suspended", 1),
    "doubtful": ("MUY DUDA", "doubtful", 2),
    "questionable": ("DUDA", "questionable", 3),
    "day-to-day": ("DÍA A DÍA", "day_to_day", 4),
    "probable": ("PROBABLE", "probable", 5),
}

BODY_MAP: dict[str, tuple[str, str]] = {
    "abdomen": ("abdomen", "m"), "achilles": ("tendón de Aquiles", "m"),
    "ankle": ("tobillo", "m"), "back": ("espalda", "f"),
    "calf": ("gemelo", "m"), "elbow": ("codo", "m"),
    "eye": ("ojo", "m"), "face": ("rostro", "m"),
    "finger": ("dedo", "m"), "foot": ("pie", "m"),
    "groin": ("ingle", "f"), "hamstring": ("isquiotibiales", "pl"),
    "hand": ("mano", "f"), "head": ("cabeza", "f"),
    "heel": ("talón", "m"), "hip": ("cadera", "f"),
    "illness": ("enfermedad", "raw"), "knee": ("rodilla", "f"),
    "leg": ("pierna", "f"), "lower back": ("zona lumbar", "f"),
    "lower leg": ("parte inferior de la pierna", "f"), "neck": ("cuello", "m"),
    "nose": ("nariz", "f"), "not injury related": ("motivo no relacionado con lesión", "raw"),
    "pectoral": ("pectoral", "m"), "personal": ("motivos personales", "raw"),
    "quad": ("cuádriceps", "m"), "quadriceps": ("cuádriceps", "m"),
    "rest": ("descanso", "raw"), "rib": ("costilla", "f"),
    "ribs": ("costillas", "pl_f"), "shin": ("tibia", "f"),
    "shoulder": ("hombro", "m"), "thigh": ("muslo", "m"),
    "thumb": ("pulgar", "m"), "toe": ("dedo del pie", "m"),
    "wrist": ("muñeca", "f"),
}

DETAIL_MAP: dict[str, str] = {
    "bruise": "contusión", "concussion": "conmoción", "contusion": "contusión",
    "fracture": "fractura", "hyperextension": "hiperextensión",
    "inflammation": "inflamación", "laceration": "laceración",
    "pinched nerve": "pinzamiento nervioso", "ruptured": "rotura",
    "soreness": "molestias", "spasm": "espasmo", "spasms": "espasmos",
    "sprain": "esguince", "strain": "distensión", "surgery": "cirugía",
    "tear": "desgarro", "tendinitis": "tendinitis", "tendinopathy": "tendinopatía",
    "not specified": "", "": "",
}

DE_DETAILS = {"esguince", "fractura", "distensión", "rotura", "cirugía", "desgarro", "hiperextensión", "laceración", "conmoción"}
SIDE_ADJ = {
    "left": {"m": "izquierdo", "f": "izquierda", "pl": "izquierdos", "pl_f": "izquierdas"},
    "right": {"m": "derecho", "f": "derecha", "pl": "derechos", "pl_f": "derechas"},
}
ART = {"m": "el", "f": "la", "pl": "los", "pl_f": "las"}
POS_ES = {"PG": "B", "SG": "E", "SF": "A", "PF": "AP", "C": "P", "G": "B/E", "F": "A/AP"}
BANNED_SPEC_RE = re.compile(r"\b(rumor\w*|fuentes|podria\w*|se teme|aproximadamente|podcast|fantasy|semanas)\b", re.I)

def _host_allowed(url: str) -> bool:
    return (urlparse(url).hostname or "").lower() in ALLOWED_HOSTS

def _team_tricode(abbr: str, display_name: str = "") -> str:
    tri = _norm_tri(abbr or "")
    if len(tri) in (2, 3) and tri.isalpha():
        return tri
    low = (display_name or "").strip().lower()
    if low in TEAM_NAME_TO_TRICODE:
        return TEAM_NAME_TO_TRICODE[low]
    for k in sorted(TEAM_NAME_TO_TRICODE, key=len, reverse=True):
        if k in low:
            return TEAM_NAME_TO_TRICODE[k]
    return tri

def _extract_espn_id(athlete: dict[str, Any]) -> str:
    aid = str(athlete.get("id") or "").strip()
    if aid.isdigit():
        return aid
    for lk in athlete.get("links") or []:
        m = re.search(r"/id/(\d+)", str(lk.get("href") or ""))
        if m:
            return m.group(1)
    hs = str(((athlete.get("headshot") or {}).get("href")) or "")
    m = re.search(r"/(\d+)\.png", hs)
    return m.group(1) if m else ""

def _reason_es(details: dict[str, Any]) -> str:
    b_raw = str(details.get("type") or "").strip().lower()
    d_raw = str(details.get("detail") or "").strip().lower()
    s_raw = str(details.get("side") or "").strip().lower()
    noun, gen = BODY_MAP.get(b_raw, (b_raw, "raw"))
    det = DETAIL_MAP.get(d_raw, d_raw if d_raw != "not specified" else "")
    if gen == "raw":
        txt = noun or det or "Parte oficial sin detalle"
        return txt[:1].upper() + txt[1:]
    adj = SIDE_ADJ.get(s_raw, {}).get(gen, "")
    body = f"{noun} {adj}".strip()
    if not det:
        txt = body
    elif det in DE_DETAILS:
        txt = f"{det} de {body}"
    else:
        txt = f"{det} en {ART[gen]} {body}"
    return txt[:1].upper() + txt[1:]

def _parse_tipoff_es(iso_utc: str) -> str:
    try:
        dt = datetime.fromisoformat(iso_utc.replace("Z", "+00:00")).astimezone(ES_TZ)
        return f"{dt.strftime('%H:%M')} {dt.tzname() or 'CET'}"
    except Exception:
        return ""

def fetch_slate(target_date: str, timeout: int = 20) -> list[dict[str, Any]]:
    ymd = target_date.replace("-", "")
    url = ESPN_SCOREBOARD_URL.format(ymd=ymd)
    if not _host_allowed(url):
        raise RuntimeError(f"Host no permitido: {url}")
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    games: list[dict[str, Any]] = []
    for ev in r.json().get("events") or []:
        comps = (ev.get("competitions") or [{}])[0].get("competitors") or []
        away = next((c for c in comps if c.get("homeAway") == "away"), {})
        home = next((c for c in comps if c.get("homeAway") == "home"), {})
        at = away.get("team") or {}
        ht = home.get("team") or {}
        a_tri = _team_tricode(at.get("abbreviation", ""), at.get("displayName", ""))
        h_tri = _team_tricode(ht.get("abbreviation", ""), ht.get("displayName", ""))
        if not a_tri or not h_tri:
            continue
        tip_utc = str(ev.get("date") or "")
        games.append({
            "game_id": str(ev.get("id") or ""),
            "matchup": f"{a_tri} @ {h_tri}",
            "away": a_tri, "home": h_tri,
            "away_name": str(at.get("shortDisplayName") or at.get("displayName") or a_tri),
            "home_name": str(ht.get("shortDisplayName") or ht.get("displayName") or h_tri),
            "tipoff_utc": tip_utc,
            "tipoff_es": _parse_tipoff_es(tip_utc),
        })
    games.sort(key=lambda g: g["tipoff_utc"])
    return games

def fetch_all_injuries(timeout: int = 20) -> tuple[list[dict[str, Any]], int, str]:
    if not _host_allowed(ESPN_INJURIES_URL):
        raise RuntimeError(f"Host no permitido: {ESPN_INJURIES_URL}")
    r = requests.get(ESPN_INJURIES_URL, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    teams = r.json().get("injuries") or []
    rows: list[dict[str, Any]] = []
    for t in teams:
        tname = str(t.get("displayName") or "")
        for item in t.get("injuries") or []:
            ath = item.get("athlete") or {}
            name = str(ath.get("displayName") or "").strip()
            st_raw = str(item.get("status") or "").strip()
            if not name or not st_raw:
                continue
            st_es, st_key, prio = STATUS_MAP.get(st_raw.lower(), (st_raw.upper(), "other", 6))
            tri = _team_tricode((ath.get("team") or {}).get("abbreviation", ""), tname)
            eid = _extract_espn_id(ath)
            pkey = f"espn:{eid}" if eid else f"name:{_slug(name)}"
            pos_raw = str((ath.get("position") or {}).get("abbreviation") or "").upper()
            rows.append({
                "player_key": pkey, "espn_id": eid, "name": name,
                "team": tri, "pos": POS_ES.get(pos_raw, pos_raw),
                "status_raw": st_raw, "status_key": st_key,
                "status_es": st_es, "status_prio": prio,
                "reason_es": _reason_es(item.get("details") or {}),
                "report_date": str(item.get("date") or ""),
            })
    fetched = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return rows, len(teams), fetched

def _enrich_players(items: list[dict[str, Any]]) -> None:
    if not items:
        return
    tls = threading.local()
    def _sess() -> requests.Session:
        if not hasattr(tls, "s"):
            s = requests.Session(); s.headers.update(HEADERS); tls.s = s
        return tls.s
    def _work(it: dict[str, Any]) -> None:
        s = _sess()
        if not it.get("espn_id"):
            hit = _lookup_espn_nba_athlete(it["name"], s)
            if hit:
                it["espn_id"] = hit["espn_id"]
        if it.get("espn_id"):
            score, stats = _fetch_athlete_stats_score(it["espn_id"], s)
            it["impact_score"] = score
            it["stats"] = stats
        else:
            it["impact_score"] = 0.0
            it["stats"] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        list(ex.map(_work, items))

def _load_state(path: Path = STATE_PATH) -> dict[str, Any]:
    if not path.is_file():
        return {"bootstrapped": False, "players": {}}
    return json.loads(path.read_text(encoding="utf-8"))

def _save_state(rows: list[dict[str, Any]], fetched: str, path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    snap = {
        r["player_key"]: {
            "name": r["name"], "team": r["team"], "espn_id": r["espn_id"],
            "status_key": r["status_key"], "status_es": r["status_es"],
            "reason_es": r["reason_es"], "report_date": r["report_date"],
        }
        for r in rows
    }
    payload = {"updated_at_utc": fetched, "bootstrapped": True, "count": len(snap), "players": snap}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def run_parte_medico(target_date: str = "", bootstrap: bool = False, no_state: bool = False) -> dict[str, Any]:
    tdate = target_date or datetime.now(NY_TZ).date().isoformat()
    all_rows, teams_seen, fetched = fetch_all_injuries()
    if bootstrap:
        if teams_seen < 10:
            raise RuntimeError(f"Respuesta ESPN incompleta ({teams_seen} equipos); bootstrap abortado.")
        _save_state(all_rows, fetched)
        return {"mode": "bootstrap", "date": tdate, "teams_seen": teams_seen, "count": len(all_rows)}

    games = fetch_slate(tdate)
    state = _load_state()
    prev_map = state.get("players") or {}
    has_prev = bool(prev_map)
    playing = {t for g in games for t in (g["away"], g["home"])}
    all_keys = {r["player_key"] for r in all_rows}
    active = []
    for r in all_rows:
        if r["team"] not in playing:
            continue
        item = dict(r)
        prev = prev_map.get(r["player_key"])
        if not has_prev:
            item["delta"], item["delta_es"] = "listed", "EN PARTE"
        elif prev is None:
            item["delta"], item["delta_es"] = "new", "NUEVA"
        elif prev.get("status_key") != r["status_key"]:
            item["delta"], item["delta_es"] = "changed", f"{prev.get('status_es', '')} → {r['status_es']}"
        else:
            item["delta"], item["delta_es"] = "same", "SIGUE"
        active.append(item)

    returned = []
    if has_prev:
        for pkey, prev in prev_map.items():
            if prev.get("team") in playing and pkey not in all_keys:
                returned.append({
                    "player_key": pkey, "espn_id": str(prev.get("espn_id") or ""),
                    "name": prev["name"], "team": prev["team"], "pos": "",
                    "status_raw": "removed", "status_key": "returned", "status_es": "SALE",
                    "status_prio": 0, "reason_es": f"Antes: {prev.get('status_es', '')}",
                    "report_date": fetched, "delta": "returned", "delta_es": "SALE DEL PARTE",
                })

    _enrich_players(active + returned)
    active.sort(key=lambda x: (x["status_prio"], -float(x.get("impact_score") or 0.0), x["name"]))
    returned.sort(key=lambda x: (-float(x.get("impact_score") or 0.0), x["name"]))

    hero = None
    cands = [p for p in active if p["status_prio"] <= 4] or active
    if cands:
        top = max(cands, key=lambda x: float(x.get("impact_score") or 0.0))
        from sports.nba.player_library import resolve_player_photo
        s = requests.Session(); s.headers.update(HEADERS)
        photo = resolve_player_photo(
            name=top["name"],
            team=top["team"],
            espn_id=top.get("espn_id", ""),
            session=s,
        )
        hp = photo.get("path")
        hero = {
            "name": top["name"], "team": top["team"], "espn_id": top.get("espn_id", ""),
            "status_es": top["status_es"], "reason_es": top["reason_es"],
            "delta_es": top["delta_es"], "impact_score": top.get("impact_score", 0.0),
            "stats": top.get("stats") or {},
            "headshot_file": str(hp) if hp else "",
            "headshot_rel": photo.get("rel_path", ""),
            "photo_status": photo.get("status", ""),
            "photo_team_changed": bool(photo.get("team_changed")),
        }

    for g in games:
        g["away_injuries"] = [p for p in active if p["team"] == g["away"]]
        g["home_injuries"] = [p for p in active if p["team"] == g["home"]]
        g["returned"] = [p for p in returned if p["team"] in (g["away"], g["home"])]

    out_cnt = sum(1 for p in active if p["status_key"] in ("out", "suspended"))
    watch_cnt = len(active) - out_cnt
    new_cnt = sum(1 for p in active if p["delta"] == "new")
    chg_cnt = sum(1 for p in active if p["delta"] == "changed")
    headline = f"Parte médico: {out_cnt} bajas y {watch_cnt} en seguimiento" if games else "Sin partidos hoy"
    note = f"{len(games)} partidos en la jornada. Novedades: {new_cnt} nuevas, {chg_cnt} cambios, {len(returned)} salidas del parte."
    all_txt = " ".join([headline, note] + [f"{p['name']} {p['reason_es']}" for p in active + returned])
    lint = lint_text(all_txt)
    spec_hits = BANNED_SPEC_RE.findall(all_txt.replace("í", "i").replace("ó", "o"))
    qa = {
        "date": tdate, "games_count": len(games), "teams_seen": teams_seen,
        "injuries_count": len(active), "returned_count": len(returned),
        "lint_score": lint.get("score", 100) if isinstance(lint, dict) else 100,
        "speculation_hits": spec_hits,
        "allowlisted_source": _host_allowed(ESPN_INJURIES_URL) and _host_allowed(ESPN_SCOREBOARD_URL.format(ymd="20260101")),
    }
    qa["all_passed"] = qa["allowlisted_source"] and not spec_hits and qa["lint_score"] >= 80

    payload = {
        "brand": "El Acta", "sport": "nba", "slot": "parte", "triggered": bool(games),
        "date": tdate, "display_date_es": _fmt_date_es(tdate), "fetched_at_utc": fetched,
        "source_name": "ESPN NBA Injuries (solo campos estructurados)",
        "headline": headline, "note": note, "has_prev_snapshot": has_prev,
        "counts": {"games": len(games), "out": out_cnt, "watch": watch_cnt, "new": new_cnt, "changed": chg_cnt, "returned": len(returned)},
        "hero_player": hero, "games": games, "returned": returned, "qa_passed": qa["all_passed"],
    }
    if games:
        out_dir = CONTENT_DIR / "nba" / "_parte" / tdate
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "parte.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / "qa_report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        lines = [headline, note, ""] + [f"{g['matchup']} ({g['tipoff_es']}): {len(g['away_injuries'])+len(g['home_injuries'])} en parte" for g in games]
        (out_dir / "parte.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if not no_state and teams_seen >= 10:
        _save_state(all_rows, fetched)
    return {"mode": "run", "date": tdate, "triggered": bool(games), "counts": payload["counts"], "hero": hero["name"] if hero else "", "hero_photo": bool(hero and hero.get("headshot_file")), "qa": qa}

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="")
    ap.add_argument("--bootstrap", action="store_true")
    ap.add_argument("--no-state", action="store_true")
    args = ap.parse_args()
    print(json.dumps(run_parte_medico(args.date, bootstrap=args.bootstrap, no_state=args.no_state), ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    sys.exit(main())
