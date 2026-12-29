from __future__ import annotations

import json
import re
import time

from core.config import NBA_DATA_DIR

WIN_BONUS = 2.0
POS_CACHE_PATH = NBA_DATA_DIR / "players_cache.json"
MIN_RE = re.compile(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?")
SUFFIXES = {"Jr.", "Sr.", "II", "III", "IV", "V", "Jr", "Sr"}


def short_player_name(full_name: str) -> str:
    parts = [p for p in (full_name or "").strip().split() if p]
    if len(parts) <= 1:
        return full_name or ""
    if parts[-1] in SUFFIXES and len(parts) >= 3:
        return f"{parts[0][0]}. {parts[-2]} {parts[-1]}"
    return f"{parts[0][0]}. {' '.join(parts[1:])}"


def parse_minutes(raw: str | None) -> tuple[float, str]:
    if not raw:
        return 0.0, "0:00"
    m = MIN_RE.match(raw)
    if not m:
        return 0.0, "0:00"
    hrs = int(m.group(1) or 0)
    mins = int(m.group(2) or 0) + hrs * 60
    secs = int(float(m.group(3) or 0))
    return mins + secs / 60.0, f"{mins}:{secs:02d}"


def compute_game_score(s: dict) -> float:
    pts = int(s.get("points") or 0)
    fgm = int(s.get("fieldGoalsMade") or 0)
    fga = int(s.get("fieldGoalsAttempted") or 0)
    ftm = int(s.get("freeThrowsMade") or 0)
    fta = int(s.get("freeThrowsAttempted") or 0)
    oreb = int(s.get("reboundsOffensive") or 0)
    dreb = int(s.get("reboundsDefensive") or 0)
    stl = int(s.get("steals") or 0)
    ast = int(s.get("assists") or 0)
    blk = int(s.get("blocks") or 0)
    pf = int(s.get("foulsPersonal") or 0)
    tov = int(s.get("turnovers") or 0)
    return (
        pts
        + 0.4 * fgm
        - 0.7 * fga
        - 0.4 * (fta - ftm)
        + 0.7 * oreb
        + 0.3 * dreb
        + stl
        + 0.7 * ast
        + 0.7 * blk
        - 0.4 * pf
        - tov
    )


def _pos_groups(pos_str: str) -> list[str]:
    p = (pos_str or "").upper().strip()
    if p in {"PG", "SG", "G", "GUARD"}:
        return ["G"]
    if p in {"SF", "PF", "F", "FORWARD"}:
        return ["F"]
    if p in {"C", "CENTER"}:
        return ["C"]
    if p in {"G-F", "F-G", "GUARD-FORWARD", "FORWARD-GUARD"}:
        return ["G", "F"]
    if p in {"F-C", "C-F", "FORWARD-CENTER", "CENTER-FORWARD"}:
        return ["F", "C"]
    return []


def _load_pos_cache() -> dict[str, str]:
    if POS_CACHE_PATH.exists():
        try:
            return json.loads(POS_CACHE_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def _save_pos_cache(cache: dict[str, str]) -> None:
    NBA_DATA_DIR.mkdir(parents=True, exist_ok=True)
    POS_CACHE_PATH.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


def _lookup_position_nba_api(person_id: int) -> str:
    try:
        from nba_api.stats.endpoints import commonplayerinfo
        info = commonplayerinfo.CommonPlayerInfo(player_id=person_id, timeout=8)
        rows = info.get_normalized_dict().get("CommonPlayerInfo", [])
        if rows:
            return str(rows[0].get("POSITION") or "").strip()
    except Exception:
        return ""
    return ""


def _compact_leader(p: dict) -> dict:
    return {
        "person_id": p["person_id"],
        "name": p["name"],
        "short_name": p["short_name"],
        "jersey": p["jersey"],
        "team": p["team"],
        "pts": p["pts"],
        "reb": p["reb"],
        "ast": p["ast"],
        "stl": p["stl"],
        "blk": p["blk"],
        "fg": p["fg"],
        "fg_pct": p["fg_pct"],
        "tp": p["tp"],
        "plus_minus": p["plus_minus"],
        "game_score": p["game_score"],
    }


def extract_games_and_performances(boxscores: list[dict]) -> tuple[list[dict], list[dict]]:
    games_summary: list[dict] = []
    performances: list[dict] = []

    for game in boxscores:
        gid = str(game.get("gameId", ""))
        home = game.get("homeTeam", {})
        away = game.get("awayTeam", {})
        hs = int(home.get("score") or 0)
        as_ = int(away.get("score") or 0)
        h_tri = home.get("teamTricode", "")
        a_tri = away.get("teamTricode", "")
        status = int(game.get("gameStatus") or 0)

        h_stats = home.get("statistics") or {}
        a_stats = away.get("statistics") or {}
        h_fg = float(h_stats.get("fieldGoalsPercentage") or 0.0)
        a_fg = float(a_stats.get("fieldGoalsPercentage") or 0.0)

        team_perfs: dict[str, list[dict]] = {h_tri: [], a_tri: []}

        for team, opp_tri, won, t_pts, o_pts in [
            (home, a_tri, hs > as_, hs, as_),
            (away, h_tri, as_ > hs, as_, hs),
        ]:
            tri = team.get("teamTricode", "")
            for p in team.get("players", []):
                s = p.get("statistics") or {}
                min_float, min_fmt = parse_minutes(s.get("minutes"))
                if p.get("played") != "1" and min_float <= 0:
                    continue
                gmsc = compute_game_score(s)
                pts = int(s.get("points") or 0)
                reb = int(s.get("reboundsTotal") or 0)
                ast = int(s.get("assists") or 0)
                stl = int(s.get("steals") or 0)
                blk = int(s.get("blocks") or 0)
                tov = int(s.get("turnovers") or 0)
                fgm = int(s.get("fieldGoalsMade") or 0)
                fga = int(s.get("fieldGoalsAttempted") or 0)
                tpm = int(s.get("threePointersMade") or 0)
                tpa = int(s.get("threePointersAttempted") or 0)
                ftm = int(s.get("freeThrowsMade") or 0)
                fta = int(s.get("freeThrowsAttempted") or 0)
                pm = int(s.get("plusMinusPoints") or 0)
                full_name = p.get("name") or f"{p.get('firstName', '')} {p.get('familyName', '')}".strip()

                rec = {
                    "person_id": int(p.get("personId") or 0),
                    "name": full_name,
                    "short_name": short_player_name(full_name),
                    "jersey": str(p.get("jerseyNum") or ""),
                    "team": tri,
                    "opp": opp_tri,
                    "won": won,
                    "score_line": f"{t_pts}-{o_pts}",
                    "raw_position": str(p.get("position") or "").strip(),
                    "starter": p.get("starter") == "1",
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
                    "tp_pct": round((tpm / tpa) * 100, 1) if tpa else 0.0,
                    "ft": f"{ftm}/{fta}",
                    "ftm": ftm,
                    "fta": fta,
                    "plus_minus": pm,
                    "game_score": round(gmsc, 1),
                    "win_bonus": WIN_BONUS if won else 0.0,
                    "mvp_score": round(gmsc + (WIN_BONUS if won else 0.0), 1),
                }
                performances.append(rec)
                team_perfs[tri].append(rec)

        away_top = sorted(team_perfs[a_tri], key=lambda x: (-x["game_score"], -x["pts"]))[:2]
        home_top = sorted(team_perfs[h_tri], key=lambda x: (-x["game_score"], -x["pts"]))[:2]

        games_summary.append({
            "game_id": gid,
            "status": status,
            "status_text": game.get("gameStatusText", ""),
            "away": a_tri,
            "away_name": away.get("teamName", a_tri),
            "away_score": as_,
            "away_fg_pct": round(a_fg * 100, 1) if a_fg <= 1 else round(a_fg, 1),
            "away_top2": [_compact_leader(p) for p in away_top],
            "home": h_tri,
            "home_name": home.get("teamName", h_tri),
            "home_score": hs,
            "home_fg_pct": round(h_fg * 100, 1) if h_fg <= 1 else round(h_fg, 1),
            "home_top2": [_compact_leader(p) for p in home_top],
            "winner": h_tri if hs > as_ else a_tri,
            "margin": abs(hs - as_),
        })

    performances.sort(key=lambda x: (-x["mvp_score"], -x["game_score"], -x["pts"]))
    return games_summary, performances


def resolve_positions(performances: list[dict], max_api_lookups: int = 12) -> None:
    cache = _load_pos_cache()
    changed = False
    lookups = 0

    for idx, p in enumerate(performances):
        pid = str(p["person_id"])
        raw = p["raw_position"]
        if _pos_groups(raw):
            p["pos_resolved"] = raw
            if pid not in cache:
                cache[pid] = raw
                changed = True
            continue
        if pid in cache and _pos_groups(cache[pid]):
            p["pos_resolved"] = cache[pid]
            continue
        if idx < 20 and lookups < max_api_lookups:
            api_pos = _lookup_position_nba_api(p["person_id"])
            lookups += 1
            time.sleep(0.35)
            if _pos_groups(api_pos):
                cache[pid] = api_pos
                p["pos_resolved"] = api_pos
                changed = True
                continue
        p["pos_resolved"] = "FLEX"

    if changed:
        _save_pos_cache(cache)


def pick_mvp_and_quinteto(performances: list[dict]) -> dict:
    if not performances:
        return {"mvp": None, "runner_up": None, "quinteto": []}

    # El MVP debe pertenecer obligatoriamente a un equipo ganador.
    winners = [p for p in performances if p.get("won")]
    winners.sort(key=lambda x: (-x["game_score"], -x["pts"], -x["plus_minus"]))

    if winners:
        mvp = winners[0]
        runner_up = winners[1] if len(winners) > 1 else None
    else:
        mvp = performances[0]
        runner_up = performances[1] if len(performances) > 1 else None

    quotas = [("G", 2), ("F", 2), ("C", 1)]
    slots: dict[str, list[dict]] = {"G": [], "F": [], "C": []}
    used_ids: set[int] = set()

    # Pasada 1: respetar posición real
    for p in performances:
        if len(used_ids) == 5:
            break
        groups = _pos_groups(p.get("pos_resolved", ""))
        for g in groups:
            cap = dict(quotas)[g]
            if len(slots[g]) < cap:
                entry = dict(p)
                entry["slot"] = g
                entry["slot_flex"] = False
                slots[g].append(entry)
                used_ids.add(p["person_id"])
                break

    # Pasada 2: reserva flexible si faltó alguna posición
    for g, cap in quotas:
        while len(slots[g]) < cap:
            cand = next((p for p in performances if p["person_id"] not in used_ids), None)
            if not cand:
                break
            entry = dict(cand)
            entry["slot"] = g
            entry["slot_flex"] = True
            slots[g].append(entry)
            used_ids.add(cand["person_id"])

    quinteto = slots["G"] + slots["F"] + slots["C"]
    return {"mvp": mvp, "runner_up": runner_up, "quinteto": quinteto}


def _fmt_es_pct_compact(val: float) -> str:
    return f"{int(val)}%" if float(val).is_integer() else f"{val:.1f}%".replace(".", ",")


def _tie_note(tied: list[dict], top: dict, is_three: bool = False) -> str:
    others = [x for x in tied if x["person_id"] != top["person_id"]]
    if not others:
        return ""
    if is_three:
        first = others[0]
        extra = f" y {len(others) - 1} más" if len(others) > 1 else ""
        return f" · Igual %: {first['short_name']} ({first['tp']}){extra}"
    if len(others) == 1:
        return f" · Emp. con {others[0]['short_name']} ({others[0]['team']})"
    return f" · Emp. con {others[0]['short_name']} y {len(others) - 1} más"


def build_signals(games: list[dict], performances: list[dict]) -> list[dict]:
    if not games or not performances:
        return []

    signals: list[dict] = []

    def _add_counting(
        tag: str,
        field: str,
        hero_sub: str,
        scale_max: float,
        ctx_fn,
    ) -> None:
        top_val = max(int(p.get(field) or 0) for p in performances)
        if top_val <= 0:
            return
        tied = [p for p in performances if int(p.get(field) or 0) == top_val]
        tied.sort(key=lambda x: (-int(bool(x.get("won"))), -x["game_score"], x["minutes_num"]))
        top = tied[0]
        sub = f"{top['team']} vs {top['opp']} · {ctx_fn(top)}{_tie_note(tied, top)}"
        signals.append({
            "type": "player_stat",
            "tag": tag,
            "hero": str(top_val),
            "hero_sub": hero_sub,
            "title": top["name"],
            "subtitle": sub,
            "person_id": top["person_id"],
            "team": top["team"],
            "jersey": top["jersey"],
            "bar_pct": round(max(12.0, min(100.0, (top_val / scale_max) * 100)), 1),
        })

    # 1. Máximo anotador
    _add_counting(
        "Máx. anotador",
        "pts",
        "PTS",
        45.0,
        lambda p: f"{p['fg']} TC ({_fmt_es_pct_compact(p['fg_pct'])}) · {p['tp']} 3P",
    )

    # 2. Más rebotes
    _add_counting(
        "Más rebotes",
        "reb",
        "REB",
        20.0,
        lambda p: f"{p['pts']} pts · {p['ast']} ast",
    )

    # 3. Más asistencias
    _add_counting(
        "Más asistencias",
        "ast",
        "AST",
        15.0,
        lambda p: f"{p['pts']} pts · {p['tov']} pér",
    )

    # 4. Mejor triplista (mín. 5 intentos; respaldo a 3 si una jornada no llega)
    min_tpa = 5
    tp_cands = [p for p in performances if int(p.get("tpa") or 0) >= min_tpa and int(p.get("tpm") or 0) >= 1]
    if not tp_cands:
        min_tpa = 3
        tp_cands = [p for p in performances if int(p.get("tpa") or 0) >= min_tpa and int(p.get("tpm") or 0) >= 1]
    if tp_cands:
        top_pct = max(float(p.get("tp_pct") or 0.0) for p in tp_cands)
        tied_tp = [p for p in tp_cands if abs(float(p.get("tp_pct") or 0.0) - top_pct) < 1e-6]
        tied_tp.sort(key=lambda x: (-int(x.get("tpm") or 0), -int(bool(x.get("won"))), -x["game_score"]))
        top = tied_tp[0]
        sub = (
            f"{top['team']} vs {top['opp']} · mín. {min_tpa} int. · {top['pts']} pts"
            f"{_tie_note(tied_tp, top, is_three=True)}"
        )
        signals.append({
            "type": "player_stat",
            "tag": "Mejor triplista",
            "hero": _fmt_es_pct_compact(top["tp_pct"]),
            "hero_sub": f"3P · {top['tp']}",
            "title": top["name"],
            "subtitle": sub,
            "person_id": top["person_id"],
            "team": top["team"],
            "jersey": top["jersey"],
            "bar_pct": round(max(12.0, min(100.0, float(top["tp_pct"]))), 1),
        })

    # 5. Más robos
    _add_counting(
        "Más robos",
        "stl",
        "ROB",
        6.0,
        lambda p: f"{p['pts']} pts · {p['ast']} ast",
    )

    # 6. Más tapones
    _add_counting(
        "Más tapones",
        "blk",
        "TAP",
        6.0,
        lambda p: f"{p['pts']} pts · {p['reb']} reb",
    )

    return signals


def detect_anomalies(games: list[dict], performances: list[dict]) -> list[str]:
    notes: list[str] = []
    for s in build_signals(games, performances):
        notes.append(f"[{s['tag']}] {s['hero']} {s['hero_sub']} — {s['title']} ({s['subtitle']})")
    return notes
