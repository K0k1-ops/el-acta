from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from core.config import CONTENT_DIR
from core.linter_es import lint_text

MESES_CORTO = [
    "", "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
]


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(round(float(val)))
    except Exception:
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except Exception:
        return default


def _fmt_range_es(start_iso: str, end_iso: str) -> str:
    s = date.fromisoformat(start_iso)
    e = date.fromisoformat(end_iso)
    if s.year == e.year and s.month == e.month:
        return f"{s.day}–{e.day} {MESES_CORTO[e.month]} {e.year}"
    if s.year == e.year:
        return f"{s.day} {MESES_CORTO[s.month]} – {e.day} {MESES_CORTO[e.month]} {e.year}"
    return f"{s.day} {MESES_CORTO[s.month]} {s.year} – {e.day} {MESES_CORTO[e.month]} {e.year}"


def _fmt_diff_signed(val: int | float) -> str:
    n = float(val)
    if n > 0:
        return f"+{int(n)}" if n.is_integer() else f"+{n:.1f}".replace(".", ",")
    if n < 0:
        return f"−{int(abs(n))}" if n.is_integer() else f"−{abs(n):.1f}".replace(".", ",")
    return "0"


def _load_window_editions(week_end: str, nba_root: Path) -> tuple[str, list[tuple[str, dict[str, Any]]]]:
    end_d = date.fromisoformat(week_end)
    start_d = end_d - timedelta(days=6)
    loaded: list[tuple[str, dict[str, Any]]] = []
    for offset in range(7):
        cur = (start_d + timedelta(days=offset)).isoformat()
        ed_path = nba_root / cur / "edition.json"
        if ed_path.is_file():
            data = json.loads(ed_path.read_text(encoding="utf-8"))
            loaded.append((cur, data))
    return start_d.isoformat(), loaded


def _standings_map(edition: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    st = edition.get("standings") or {}
    for conf_key in ("east", "west"):
        for row in st.get(conf_key) or []:
            tri = str(row.get("tricode") or "").upper()
            if tri:
                out[tri] = {
                    "tricode": tri,
                    "name": str(row.get("name") or tri),
                    "city": str(row.get("city") or ""),
                    "conf": "Este" if conf_key == "east" else "Oeste",
                    "rank": _safe_int(row.get("rank")),
                    "w": _safe_int(row.get("w")),
                    "l": _safe_int(row.get("l")),
                    "pct": round(_safe_float(row.get("pct")), 3),
                    "diff": round(_safe_float(row.get("diff")), 1),
                    "streak": str(row.get("streak") or "—"),
                    "l10": str(row.get("l10") or "—"),
                    "gb": str(row.get("gb") or "—"),
                }
    return out


def build_weekly_balance(week_end: str, nba_root: Path | None = None) -> dict[str, Any]:
    root = nba_root or (CONTENT_DIR / "nba")
    week_start, editions = _load_window_editions(week_end, root)
    if not editions:
        raise FileNotFoundError(
            f"No hay archivos edition.json en la ventana {week_start} .. {week_end} dentro de {root}."
        )

    days_found = [d for d, _ in editions]
    days_count = len(days_found)

    seen_game_ids: set[str] = set()
    games: list[dict[str, Any]] = []
    team_stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"tricode": "", "name": "", "gp": 0, "w": 0, "l": 0, "pf": 0, "pa": 0}
    )
    game_checks_ok = True
    score_check_errors: list[str] = []

    for slate_date, ed in editions:
        for g in ed.get("games") or []:
            gid = str(g.get("game_id") or "")
            if gid and gid in seen_game_ids:
                continue
            if gid:
                seen_game_ids.add(gid)

            away = str(g.get("away") or "").upper()
            home = str(g.get("home") or "").upper()
            a_pts = _safe_int(g.get("away_score"))
            h_pts = _safe_int(g.get("home_score"))
            if not away or not home or a_pts <= 0 or h_pts <= 0 or a_pts == h_pts:
                game_checks_ok = False
                score_check_errors.append(f"{gid or slate_date}: marcador inválido {away} {a_pts}-{h_pts} {home}")
                continue

            winner_calc = home if h_pts > a_pts else away
            loser_calc = away if h_pts > a_pts else home
            margin_calc = abs(h_pts - a_pts)
            raw_winner = str(g.get("winner") or winner_calc).upper()
            raw_margin = g.get("margin")
            if raw_winner != winner_calc or (raw_margin is not None and _safe_int(raw_margin) != margin_calc):
                game_checks_ok = False
                score_check_errors.append(
                    f"{gid}: discrepancia winner={raw_winner}/{winner_calc} margin={raw_margin}/{margin_calc}"
                )

            games.append({
                "game_id": gid,
                "slate_date": slate_date,
                "away": away,
                "away_name": str(g.get("away_name") or away),
                "away_score": a_pts,
                "home": home,
                "home_name": str(g.get("home_name") or home),
                "home_score": h_pts,
                "winner": winner_calc,
                "loser": loser_calc,
                "margin": margin_calc,
                "total": a_pts + h_pts,
            })

            t_away = team_stats[away]
            t_away["tricode"] = away
            t_away["name"] = str(g.get("away_name") or away)
            t_away["gp"] += 1
            t_away["pf"] += a_pts
            t_away["pa"] += h_pts
            t_away["w" if winner_calc == away else "l"] += 1

            t_home = team_stats[home]
            t_home["tricode"] = home
            t_home["name"] = str(g.get("home_name") or home)
            t_home["gp"] += 1
            t_home["pf"] += h_pts
            t_home["pa"] += a_pts
            t_home["w" if winner_calc == home else "l"] += 1

    games_count = len(games)
    total_points = sum(g["total"] for g in games)
    avg_total_pts = round(total_points / games_count, 1) if games_count else 0.0
    close_games = sum(1 for g in games if g["margin"] <= 5)
    blowouts = sum(1 for g in games if g["margin"] >= 20)

    closest_game = min(games, key=lambda g: (g["margin"], -g["total"], g["game_id"])) if games else None
    biggest_margin_game = max(games, key=lambda g: (g["margin"], g["total"], g["game_id"])) if games else None

    teams_list = []
    for t in team_stats.values():
        diff = t["pf"] - t["pa"]
        teams_list.append({
            **t,
            "diff": diff,
            "avg_diff": round(diff / t["gp"], 1) if t["gp"] else 0.0,
            "record": f"{t['w']}-{t['l']}",
        })
    top_teams = sorted(
        teams_list,
        key=lambda t: (-t["w"], t["l"], -t["diff"], t["tricode"]),
    )[:5]

    # Rendimientos individuales (sin promedios engañosos: solo top_performances + MVP diarios)
    seen_perf: set[tuple[str, int]] = set()
    performances: list[dict[str, Any]] = []
    appearances: dict[int, dict[str, Any]] = {}
    mvp_counts: dict[int, int] = defaultdict(int)

    for slate_date, ed in editions:
        mvp_day = ed.get("mvp") or {}
        mvp_pid = _safe_int(mvp_day.get("person_id"))
        if mvp_pid:
            mvp_counts[mvp_pid] += 1

        for p in ed.get("top_performances") or []:
            pid = _safe_int(p.get("person_id"))
            if not pid or (slate_date, pid) in seen_perf:
                continue
            seen_perf.add((slate_date, pid))
            rec = {
                "slate_date": slate_date,
                "person_id": pid,
                "name": str(p.get("name") or ""),
                "short_name": str(p.get("short_name") or p.get("name") or ""),
                "team": str(p.get("team") or ""),
                "opp": str(p.get("opp") or ""),
                "won": bool(p.get("won")),
                "score_line": str(p.get("score_line") or ""),
                "pts": _safe_int(p.get("pts")),
                "reb": _safe_int(p.get("reb")),
                "ast": _safe_int(p.get("ast")),
                "stl": _safe_int(p.get("stl")),
                "blk": _safe_int(p.get("blk")),
                "fg": str(p.get("fg") or ""),
                "fg_pct": round(_safe_float(p.get("fg_pct")), 1),
                "tp": str(p.get("tp") or ""),
                "plus_minus": _safe_int(p.get("plus_minus")),
                "game_score": round(_safe_float(p.get("game_score")), 1),
                "mvp_score": round(_safe_float(p.get("mvp_score")), 1),
            }
            performances.append(rec)
            app = appearances.setdefault(
                pid,
                {
                    "person_id": pid,
                    "name": rec["name"],
                    "short_name": rec["short_name"],
                    "team": rec["team"],
                    "top15_count": 0,
                    "mvp_count": 0,
                    "best_gmsc": rec["game_score"],
                },
            )
            app["top15_count"] += 1
            if rec["game_score"] > app["best_gmsc"]:
                app["best_gmsc"] = rec["game_score"]

    for pid, cnt in mvp_counts.items():
        if pid in appearances:
            appearances[pid]["mvp_count"] = cnt

    top_single_games = sorted(
        performances,
        key=lambda p: (-p["game_score"], -p["mvp_score"], -p["pts"], p["person_id"]),
    )[:5]
    top_frequent = sorted(
        appearances.values(),
        key=lambda a: (-a["mvp_count"], -a["top15_count"], -a["best_gmsc"], a["person_id"]),
    )[:5]
    hero_perf = top_single_games[0] if top_single_games else None

    # Clasificación actual (último día de la ventana) + movimiento vs primer día disponible
    first_st = _standings_map(editions[0][1])
    last_st = _standings_map(editions[-1][1])
    east_top5 = sorted(
        [r for r in last_st.values() if r["conf"] == "Este"],
        key=lambda r: (r["rank"], -r["pct"]),
    )[:5]
    west_top5 = sorted(
        [r for r in last_st.values() if r["conf"] == "Oeste"],
        key=lambda r: (r["rank"], -r["pct"]),
    )[:5]

    movers_up: list[dict[str, Any]] = []
    movers_down: list[dict[str, Any]] = []
    if days_count >= 2:
        deltas = []
        for tri, cur in last_st.items():
            prev = first_st.get(tri)
            if not prev:
                continue
            rank_change = prev["rank"] - cur["rank"]
            w_delta = cur["w"] - prev["w"]
            l_delta = cur["l"] - prev["l"]
            deltas.append({
                "tricode": tri,
                "name": cur["name"],
                "conf": cur["conf"],
                "from_rank": prev["rank"],
                "to_rank": cur["rank"],
                "rank_change": rank_change,
                "window_delta": f"+{w_delta}/+{l_delta}" if w_delta >= 0 and l_delta >= 0 else f"{w_delta}/{l_delta}",
                "record": f"{cur['w']}-{cur['l']}",
                "streak": cur["streak"],
            })
        movers_up = sorted(
            [d for d in deltas if d["rank_change"] > 0],
            key=lambda d: (-d["rank_change"], d["to_rank"], d["tricode"]),
        )[:3]
        movers_down = sorted(
            [d for d in deltas if d["rank_change"] < 0],
            key=lambda d: (d["rank_change"], -d["to_rank"], d["tricode"]),
        )[:3]

    # Textos editoriales deterministas
    display_range = _fmt_range_es(days_found[0], days_found[-1])
    window_label = f"{days_count}/7 jornadas"
    if hero_perf:
        pm_txt = _fmt_diff_signed(hero_perf["plus_minus"])
        fg_txt = f" ({hero_perf['fg']} TC)" if hero_perf.get("fg") else ""
        headline = (
            f"{hero_perf['name']} ({hero_perf['team']}) firma el pico de la semana: "
            f"{hero_perf['pts']} PTS, {hero_perf['reb']} REB, {hero_perf['ast']} AST{fg_txt}, "
            f"{pm_txt} en cancha."
        )
    else:
        headline = f"Balance de {games_count} partidos entre el {display_range}."

    note_parts = [
        f"En {days_count} de 7 jornadas registradas ({display_range}) se disputaron {games_count} partidos "
        f"con una media de {f'{avg_total_pts:.1f}'.replace('.', ',')} puntos totales.",
        f"{close_games} partidos se decidieron por 5 puntos o menos y {blowouts} por 20 o más.",
    ]
    if top_teams:
        lead = top_teams[0]
        note_parts.append(
            f"Mejor balance en la ventana: {lead['tricode']} ({lead['record']}, {_fmt_diff_signed(lead['diff'])})."
        )
    if movers_up:
        mv = movers_up[0]
        note_parts.append(
            f"Mayor subida en clasificación: {mv['tricode']} ({mv['from_rank']}º a {mv['to_rank']}º en el {mv['conf']})."
        )
    note = " ".join(note_parts)

    lint_res = lint_text(f"{headline} {note}", label="balance", is_social=True)
    if isinstance(lint_res, dict):
        lint_ok = bool(lint_res.get("ok", lint_res.get("passed", len(lint_res.get("issues", [])) == 0)))
        lint_info: Any = lint_res
    else:
        lint_ok = bool(getattr(lint_res, "ok", getattr(lint_res, "passed", True)))
        lint_info = {"repr": repr(lint_res)}

    qa_checks = {
        "has_games": games_count > 0,
        "games_math_ok": game_checks_ok,
        "standings_present": len(east_top5) >= 5 and len(west_top5) >= 5,
        "performances_present": len(top_single_games) >= 5,
        "lint_ok": lint_ok,
    }
    qa_report = {
        "week_end": week_end,
        "all_passed": all(qa_checks.values()),
        "checks": qa_checks,
        "score_errors": score_check_errors,
        "lint": lint_info,
    }

    payload: dict[str, Any] = {
        "brand": "El Acta",
        "sport": "nba",
        "slot": "balance",
        "week_start": week_start,
        "week_end": week_end,
        "days_found": days_found,
        "days_count": days_count,
        "is_complete_week": days_count == 7,
        "window_label": window_label,
        "display_range_es": display_range,
        "games_count": games_count,
        "total_points": total_points,
        "avg_total_pts": avg_total_pts,
        "close_games": close_games,
        "blowouts": blowouts,
        "closest_game": closest_game,
        "biggest_margin_game": biggest_margin_game,
        "top_teams": top_teams,
        "hero_performance": hero_perf,
        "top_single_games": top_single_games,
        "top_frequent": top_frequent,
        "standings_snapshot_date": days_found[-1],
        "standings_compare_from": days_found[0] if days_count >= 2 else None,
        "east_top5": east_top5,
        "west_top5": west_top5,
        "movers_up": movers_up,
        "movers_down": movers_down,
        "headline": headline,
        "note": note,
        "qa_passed": qa_report["all_passed"],
    }
    return {"balance": payload, "qa": qa_report}


def write_weekly_balance(week_end: str, nba_root: Path | None = None) -> Path:
    root = nba_root or (CONTENT_DIR / "nba")
    result = build_weekly_balance(week_end, nba_root=root)
    payload = result["balance"]
    qa = result["qa"]

    out_dir = root / "_weekly" / week_end
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "balance.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "qa_report.json").write_text(
        json.dumps(qa, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        f"EL ACTA · BALANCE SEMANAL ({payload['display_range_es']})",
        f"{payload['window_label']} · {payload['games_count']} partidos · media {f'{payload["avg_total_pts"]:.1f}'.replace('.', ',')} pts",
        "",
        payload["headline"],
        payload["note"],
    ]
    if payload["top_teams"]:
        lines.append("")
        lines.append("Equipos en la ventana:")
        for t in payload["top_teams"][:3]:
            lines.append(f"- {t['tricode']}: {t['record']} ({_fmt_diff_signed(t['diff'])})")
    (out_dir / "balance.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera balance.json semanal determinista para El Acta NBA.")
    parser.add_argument("--date", required=True, help="Fecha de cierre YYYY-MM-DD (normalmente el domingo)")
    args = parser.parse_args()

    date.fromisoformat(args.date)
    out_dir = write_weekly_balance(args.date)
    qa = json.loads((out_dir / "qa_report.json").read_text(encoding="utf-8"))
    b = json.loads((out_dir / "balance.json").read_text(encoding="utf-8"))
    print(f"OK balance semanal -> {out_dir}")
    print(f"Ventana: {b['display_range_es']} ({b['window_label']}) | partidos={b['games_count']} | qa_all_passed={qa['all_passed']}")
    print("Headline:", b["headline"])
    print("QA checks:", qa["checks"])
    if not qa["all_passed"]:
        print("QA detalle:", json.dumps(qa, ensure_ascii=False, indent=2))
    return 0 if qa["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
