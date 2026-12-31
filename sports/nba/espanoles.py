from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from core.config import NBA_DATA_DIR, ROOT
from sports.nba.metrics import compute_game_score, parse_minutes, short_player_name

SPANISH_CONFIG_PATH = NBA_DATA_DIR / "spanish_players.json"
PARTE_STATE_PATH = ROOT / "state" / "parte_medico_seen.json"

CRITERIA_NOTE = (
    "Criterio: Game Score (Hollinger) sobre box score oficial; "
    "desempate por victoria, puntos y minutos."
)

_REASON_MAP = {
    "INACTIVE_GLEAGUE_ON_ASSIGNMENT": ("gleague", "G LEAGUE", "Asignado a G League"),
    "INACTIVE_GLEAGUE_TWOWAY": ("gleague", "G LEAGUE", "G League (contrato dual)"),
    "INACTIVE_INJURY": ("injury", "BAJA", "Baja médica"),
    "DNP_INJURY_ILLNESS": ("injury", "BAJA", "Baja por lesión o enfermedad"),
    "DNP_ILLNESS": ("injury", "BAJA", "Enfermedad"),
    "DNP_REST": ("dnp", "DESCANSO", "Descanso programado"),
    "DNP_COACH_DECISION": ("dnp", "DNP", "Decisión técnica"),
    "DNP_NOT_WITH_TEAM": ("inactive", "AUSENTE", "No estuvo con el equipo"),
    "INACTIVE_NOT_WITH_TEAM": ("inactive", "AUSENTE", "No estuvo con el equipo"),
    "INACTIVE_SUSPENSION": ("inactive", "SANCIÓN", "Sanción"),
    "INACTIVE_PERSONAL": ("inactive", "PERSONAL", "Motivos personales"),
    "DNP_PERSONAL": ("inactive", "PERSONAL", "Motivos personales"),
    "INACTIVE_HEALTH_AND_SAFETY": ("injury", "BAJA", "Protocolo médico"),
}

_DESC_TERMS = [
    (re.compile(r"\bcoach'?s decision\b", re.I), "Decisión técnica"),
    (re.compile(r"\bg league\s*-\s*on assignment\b", re.I), "Asignado a G League"),
    (re.compile(r"\bg league\s*-\s*two-?way\b", re.I), "G League (contrato dual)"),
    (re.compile(r"\bg league\b", re.I), "G League"),
    (re.compile(r"\binjury/illness\s*-\s*", re.I), ""),
    (re.compile(r"\billness\b", re.I), "Enfermedad"),
    (re.compile(r"\brest\b", re.I), "Descanso"),
    (re.compile(r"\bpersonal reasons?\b", re.I), "Motivos personales"),
    (re.compile(r"\bleft\b", re.I), "izquierdo/a"),
    (re.compile(r"\bright\b", re.I), "derecho/a"),
    (re.compile(r"\bankle\b", re.I), "tobillo"),
    (re.compile(r"\bknee\b", re.I), "rodilla"),
    (re.compile(r"\bfoot\b", re.I), "pie"),
    (re.compile(r"\bback\b", re.I), "espalda"),
    (re.compile(r"\bhamstring\b", re.I), "isquiotibiales"),
    (re.compile(r"\bshoulder\b", re.I), "hombro"),
    (re.compile(r"\bwrist\b", re.I), "muñeca"),
    (re.compile(r"\bcalf\b", re.I), "gemelo"),
    (re.compile(r"\bhip\b", re.I), "cadera"),
    (re.compile(r"\bsprain\b", re.I), "esguince"),
    (re.compile(r"\bsoreness\b", re.I), "molestias"),
    (re.compile(r"\bstrain\b", re.I), "distensión"),
    (re.compile(r"\bconcussion\b", re.I), "conmoción"),
    (re.compile(r"\bsurgery\b", re.I), "cirugía"),
]

_STATUS_SORT_RANK = {
    "played": 0,
    "dnp": 1,
    "injury": 2,
    "gleague": 3,
    "inactive": 4,
    "no_game": 5,
}


def _norm_name(text: str) -> str:
    raw = unicodedata.normalize("NFKD", str(text or ""))
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", raw).strip().lower()


def load_spanish_roster(path: Path = SPANISH_CONFIG_PATH) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    players = data.get("players") if isinstance(data, dict) else data
    if not isinstance(players, list):
        return []
    return [p for p in players if isinstance(p, dict) and p.get("name")]


def _load_parte_index(path: Path = PARTE_STATE_PATH) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    players = data.get("players")
    return players if isinstance(players, dict) else {}


def _is_parte_recent(report_date: str, slate_date: str, max_days: int = 21) -> bool:
    if not report_date:
        return True
    try:
        r_dt = datetime.fromisoformat(report_date.replace("Z", "+00:00"))
        s_dt = datetime.fromisoformat(f"{slate_date}T23:59:59+00:00")
        return abs(s_dt - r_dt) <= timedelta(days=max_days)
    except Exception:
        return True


def _translate_desc(raw_desc: str) -> str:
    txt = re.sub(r"\s+", " ", str(raw_desc or "")).strip(" -;")
    if not txt:
        return ""
    out = txt
    for rx, rep in _DESC_TERMS:
        out = rx.sub(rep, out)
    out = re.sub(r"\s+", " ", out).strip(" -;")
    if not out:
        return txt
    return out[0].upper() + out[1:]


def _classify_absence(
    raw_player: dict[str, Any],
    parte_entry: dict[str, Any] | None,
    slate_date: str,
) -> tuple[str, str, str]:
    reason = str(raw_player.get("notPlayingReason") or "").strip().upper()
    desc_raw = str(raw_player.get("notPlayingDescription") or "").strip()
    p_status = str(raw_player.get("status") or "").strip().upper()

    parte_reason = ""
    if parte_entry and _is_parte_recent(str(parte_entry.get("report_date") or ""), slate_date):
        parte_reason = str(parte_entry.get("reason_es") or "").strip()

    if "GLEAGUE" in reason or "G LEAGUE" in desc_raw.upper() or "G-LEAGUE" in desc_raw.upper():
        base_detail = "G League (contrato dual)" if ("TWO" in reason or "TWO" in desc_raw.upper()) else "Asignado a G League"
        return "gleague", "G LEAGUE", base_detail

    if reason in _REASON_MAP:
        code, label, base_detail = _REASON_MAP[reason]
        if code == "injury":
            detail = _translate_desc(desc_raw) or parte_reason or base_detail
        elif desc_raw:
            detail = _translate_desc(desc_raw)
        else:
            detail = base_detail
        return code, label, detail

    if desc_raw:
        low = desc_raw.lower()
        if "coach" in low:
            return "dnp", "DNP", "Decisión técnica"
        if "rest" in low:
            return "dnp", "DESCANSO", "Descanso"
        if any(k in low for k in ("illness", "injury", "sprain", "strain", "sore", "fracture", "knee", "ankle", "foot")):
            return "injury", "BAJA", _translate_desc(desc_raw) or parte_reason or "Baja médica"
        return "inactive", "INACTIVO", _translate_desc(desc_raw)

    if p_status == "ACTIVE":
        if parte_entry and str(parte_entry.get("status_key") or "").lower() == "out" and parte_reason:
            return "injury", "BAJA", parte_reason
        return "dnp", "DNP", "En el acta, sin minutos (decisión técnica)"

    if parte_entry and parte_reason and str(parte_entry.get("status_key") or "").lower() in {"out", "doubtful"}:
        return "injury", "BAJA", parte_reason
    return "inactive", "INACTIVO", "Inactivo en el acta"


def _fmt_summary_counts(counts: dict[str, int]) -> str:
    parts: list[str] = []
    labels = [
        ("played", "en pista", "en pista"),
        ("dnp", "DNP", "DNP"),
        ("injury", "baja", "bajas"),
        ("gleague", "G League", "G League"),
        ("inactive", "inactivo", "inactivos"),
        ("no_game", "sin partido", "sin partido"),
    ]
    for key, sg, pl in labels:
        n = int(counts.get(key) or 0)
        if n > 0:
            parts.append(f"{n} {sg if n == 1 else pl}")
    return " · ".join(parts)


def build_spanish_report(
    boxscores: list[dict[str, Any]],
    games_summary: list[dict[str, Any]],
    slate_date: str,
    roster_path: Path = SPANISH_CONFIG_PATH,
    parte_state_path: Path = PARTE_STATE_PATH,
) -> dict[str, Any]:
    roster = load_spanish_roster(roster_path)
    if not roster:
        return {
            "mode": "none",
            "badge": "SIN DATOS",
            "headline": "Sin plantilla española configurada",
            "summary_line": "",
            "criteria_note": CRITERIA_NOTE,
            "counts": {"total": 0, "played": 0, "dnp": 0, "injury": 0, "gleague": 0, "inactive": 0, "no_game": 0},
            "hero": None,
            "players": [],
        }

    parte_idx = _load_parte_index(parte_state_path)
    by_pid: dict[int, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for item in roster:
        pid = int(item.get("person_id") or 0)
        if pid:
            by_pid[pid] = item
        by_name[_norm_name(item["name"])] = item

    found: dict[str, dict[str, Any]] = {}
    teams_played: set[str] = set()
    for g in games_summary or []:
        if isinstance(g, dict):
            if g.get("away"):
                teams_played.add(str(g["away"]))
            if g.get("home"):
                teams_played.add(str(g["home"]))

    for game in boxscores or []:
        gid = str(game.get("gameId") or "")
        home = game.get("homeTeam") or {}
        away = game.get("awayTeam") or {}
        hs = int(home.get("score") or 0)
        as_ = int(away.get("score") or 0)
        h_tri = str(home.get("teamTricode") or "")
        a_tri = str(away.get("teamTricode") or "")
        if h_tri:
            teams_played.add(h_tri)
        if a_tri:
            teams_played.add(a_tri)

        for team_obj, opp_tri, won, t_pts, o_pts, is_home in [
            (home, a_tri, hs > as_, hs, as_, True),
            (away, h_tri, as_ > hs, as_, hs, False),
        ]:
            tri = str(team_obj.get("teamTricode") or "")
            for p in team_obj.get("players") or []:
                pid = int(p.get("personId") or 0)
                full_name = str(p.get("name") or f"{p.get('firstName', '')} {p.get('familyName', '')}").strip()
                cfg = by_pid.get(pid) or by_name.get(_norm_name(full_name))
                if not cfg:
                    continue
                key = str(cfg.get("person_id") or cfg["name"])
                found[key] = {
                    "game_id": gid,
                    "team": tri,
                    "opp": opp_tri,
                    "is_home": is_home,
                    "won": won,
                    "score_line": f"{t_pts}-{o_pts}",
                    "raw_player": p,
                }

    rows: list[dict[str, Any]] = []
    counts = {
        "total": len(roster),
        "played": 0,
        "dnp": 0,
        "injury": 0,
        "gleague": 0,
        "inactive": 0,
        "no_game": 0,
    }

    for cfg in roster:
        pid = int(cfg.get("person_id") or 0)
        espn_id = str(cfg.get("espn_id") or "")
        key = str(pid or cfg["name"])
        name = str(cfg["name"])
        jersey = str(cfg.get("jersey") or "")
        pos = str(cfg.get("pos") or "")
        fallback_team = str(cfg.get("team") or "")

        parte_entry = parte_idx.get(f"espn:{espn_id}") if espn_id else None
        hit = found.get(key)

        if hit:
            rp = hit["raw_player"]
            team = hit["team"] or fallback_team
            jersey = str(rp.get("jerseyNum") or jersey)
            pos = str(rp.get("position") or pos)
            s = rp.get("statistics") or {}
            min_float, min_fmt = parse_minutes(s.get("minutes"))
            did_play = (str(rp.get("played")) == "1") or (min_float > 0)

            if did_play:
                gmsc = round(compute_game_score(s), 1)
                fgm = int(s.get("fieldGoalsMade") or 0)
                fga = int(s.get("fieldGoalsAttempted") or 0)
                tpm = int(s.get("threePointersMade") or 0)
                tpa = int(s.get("threePointersAttempted") or 0)
                ftm = int(s.get("freeThrowsMade") or 0)
                fta = int(s.get("freeThrowsAttempted") or 0)
                pts = int(s.get("points") or 0)
                reb = int(s.get("reboundsTotal") or 0)
                ast = int(s.get("assists") or 0)
                stl = int(s.get("steals") or 0)
                blk = int(s.get("blocks") or 0)
                tov = int(s.get("turnovers") or 0)
                pm = int(s.get("plusMinusPoints") or 0)
                counts["played"] += 1
                rows.append({
                    "person_id": pid,
                    "espn_id": espn_id,
                    "name": name,
                    "short_name": short_player_name(name),
                    "team": team,
                    "jersey": jersey,
                    "pos": pos,
                    "played": True,
                    "status_code": "played",
                    "status_label": "JUGÓ",
                    "status_detail": "",
                    "game_id": hit["game_id"],
                    "opp": hit["opp"],
                    "is_home": hit["is_home"],
                    "won": hit["won"],
                    "score_line": hit["score_line"],
                    "starter": str(rp.get("starter")) == "1",
                    "minutes": min_fmt,
                    "minutes_num": round(min_float, 1),
                    "pts": pts,
                    "reb": reb,
                    "ast": ast,
                    "stl": stl,
                    "blk": blk,
                    "tov": tov,
                    "fg": f"{fgm}/{fga}",
                    "fgm": fgm,
                    "fga": fga,
                    "fg_pct": round((fgm / fga) * 100, 1) if fga else 0.0,
                    "tp": f"{tpm}/{tpa}",
                    "tpm": tpm,
                    "tpa": tpa,
                    "ft": f"{ftm}/{fta}",
                    "ftm": ftm,
                    "fta": fta,
                    "plus_minus": pm,
                    "game_score": gmsc,
                })
                continue

            code, label, detail = _classify_absence(rp, parte_entry, slate_date)
            counts[code] += 1
            rows.append({
                "person_id": pid,
                "espn_id": espn_id,
                "name": name,
                "short_name": short_player_name(name),
                "team": team,
                "jersey": jersey,
                "pos": pos,
                "played": False,
                "status_code": code,
                "status_label": label,
                "status_detail": detail,
                "game_id": hit["game_id"],
                "opp": hit["opp"],
                "is_home": hit["is_home"],
                "won": hit["won"],
                "score_line": hit["score_line"],
                "game_score": None,
            })
            continue

        p_team = str((parte_entry or {}).get("team") or "").strip().upper()
        team = p_team or fallback_team
        parte_out = (
            parte_entry
            and str(parte_entry.get("status_key") or "").lower() == "out"
            and _is_parte_recent(str(parte_entry.get("report_date") or ""), slate_date)
        )
        parte_reason = str((parte_entry or {}).get("reason_es") or "").strip() if parte_out else ""

        if team and team in teams_played:
            if parte_out:
                code, label = "injury", "BAJA"
                detail = parte_reason or "Baja médica (fuera de acta)"
            else:
                code, label = "inactive", "FUERA"
                detail = "Su equipo jugó, pero no figura en el acta"
        else:
            code, label = "no_game", "SIN PARTIDO"
            detail = f"Equipo sin partido · Baja: {parte_reason}" if parte_reason else "Equipo sin partido en esta jornada"

        counts[code] += 1
        rows.append({
            "person_id": pid,
            "espn_id": espn_id,
            "name": name,
            "short_name": short_player_name(name),
            "team": team,
            "jersey": jersey,
            "pos": pos,
            "played": False,
            "status_code": code,
            "status_label": label,
            "status_detail": detail,
            "game_id": "",
            "opp": "",
            "is_home": None,
            "won": None,
            "score_line": "",
            "game_score": None,
        })

    played_rows = [r for r in rows if r["played"]]
    played_rows.sort(
        key=lambda r: (
            -float(r.get("game_score") or 0.0),
            -int(bool(r.get("won"))),
            -int(r.get("pts") or 0),
            -float(r.get("minutes_num") or 0.0),
            r["name"],
        )
    )
    absent_rows = [r for r in rows if not r["played"]]
    absent_rows.sort(key=lambda r: (_STATUS_SORT_RANK.get(r["status_code"], 9), r["team"], r["name"]))
    ordered = played_rows + absent_rows

    if len(played_rows) >= 2:
        mode = "mvp"
        badge = "MVP ESPAÑOL"
        hero = played_rows[0]
        headline = f"MVP español: {hero['name']}"
    elif len(played_rows) == 1:
        mode = "single"
        badge = "ÚNICO ESPAÑOL EN PISTA"
        hero = played_rows[0]
        headline = f"Único español en pista: {hero['name']}"
    else:
        mode = "none"
        badge = "SIN ESPAÑOLES EN PISTA"
        hero = None
        headline = "Noche sin españoles en pista"

    return {
        "mode": mode,
        "badge": badge,
        "headline": headline,
        "summary_line": _fmt_summary_counts(counts),
        "criteria_note": CRITERIA_NOTE,
        "counts": counts,
        "hero": hero,
        "players": ordered,
    }
