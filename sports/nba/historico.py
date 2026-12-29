from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from core.config import CONTENT_DIR
from core.linter_es import lint_text


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _candidate_pool(edition: dict[str, Any]) -> list[dict[str, Any]]:
    pool: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for key in ("mvp", "runner_up"):
        item = edition.get(key)
        if isinstance(item, dict):
            pid = str(item.get("person_id") or item.get("name") or "")
            gid = str(item.get("game_id") or item.get("score_line") or "")
            if (pid, gid) not in seen:
                seen.add((pid, gid))
                pool.append(item)
    for key in ("top_performances", "quinteto"):
        arr = edition.get(key)
        if isinstance(arr, list):
            for item in arr:
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("person_id") or item.get("name") or "")
                gid = str(item.get("game_id") or item.get("score_line") or "")
                if (pid, gid) not in seen:
                    seen.add((pid, gid))
                    pool.append(item)
    return pool


def evaluate_historico(edition: dict[str, Any], slate_date: str) -> dict[str, Any] | None:
    candidates: list[dict[str, Any]] = []

    # 1) Actuaciones individuales deterministas
    for p in _candidate_pool(edition):
        pts = _safe_int(p.get("pts"))
        reb = _safe_int(p.get("reb"))
        ast = _safe_int(p.get("ast"))
        stl = _safe_int(p.get("stl"))
        blk = _safe_int(p.get("blk"))
        fga = _safe_int(p.get("fga"))
        fgm = _safe_int(p.get("fgm"))
        fg_pct = _safe_float(p.get("fg_pct"))
        game_score = _safe_float(p.get("game_score"))

        dd_cats = sum(1 for v in (pts, reb, ast, stl, blk) if v >= 10)
        name = str(p.get("name") or p.get("short_name") or "Jugador").strip()
        team = str(p.get("team") or "").strip()
        opp = str(p.get("opp") or "").strip()
        score_line = str(p.get("score_line") or "").strip()
        match_lbl = f"{team} vs {opp}" if (team and opp) else team
        if score_line:
            match_lbl = f"{match_lbl} ({score_line})".strip()

        reasons: list[tuple[str, float, str, str]] = []
        if pts >= 50:
            reasons.append(("HISTÓRICO", 100.0 + pts, f"{pts} PTS", f"{name} · {match_lbl}"))
        elif pts >= 45:
            reasons.append(("ANOMALÍA", 85.0 + pts, f"{pts} PTS", f"{name} · {match_lbl}"))
        if dd_cats >= 3 and (pts >= 25 or (reb >= 15 and ast >= 12)):
            reasons.append(("ANOMALÍA", 88.0 + pts * 0.5 + reb + ast, f"{pts}/{reb}/{ast}", f"Triple-doble · {name}"))
        if fga >= 18 and fg_pct >= 72.0:
            reasons.append(("ANOMALÍA", 82.0 + fg_pct, f"{fg_pct:.1f}% TC", f"{fgm}/{fga} · {name}"))
        if game_score >= 42.0:
            reasons.append(("HISTÓRICO", 90.0 + game_score, f"{game_score:.1f} GmSc", f"{name} · {match_lbl}"))

        for label, score, hero, hero_sub in reasons:
            stats_line = (
                f"{pts} PTS · {reb} REB · {ast} AST"
                + (f" · {stl} ROB" if stl >= 3 else "")
                + (f" · {blk} TAP" if blk >= 3 else "")
            )
            fg_str = str(p.get("fg") or (f"{fgm}/{fga}" if fga else ""))
            tp_str = str(p.get("tp") or "")
            detail_parts = [stats_line]
            if fg_str:
                detail_parts.append(f"TC {fg_str}")
            if tp_str:
                detail_parts.append(f"3P {tp_str}")
            candidates.append(
                {
                    "kind": "player",
                    "label": label,
                    "score": score,
                    "hero": hero,
                    "hero_sub": hero_sub,
                    "title": name,
                    "subtitle": match_lbl,
                    "person_id": _safe_int(p.get("person_id")),
                    "team": team,
                    "jersey": str(p.get("jersey") or ""),
                    "metrics": [
                        {"label": "Puntos", "value": str(pts)},
                        {"label": "Rebotes", "value": str(reb)},
                        {"label": "Asistencias", "value": str(ast)},
                        {"label": "Game Score", "value": f"{game_score:.1f}" if game_score else "—"},
                    ],
                    "headline": f"{name} firma una marca de {hero.lower()} en {team or 'NBA'}.",
                    "note": " · ".join(detail_parts) + ".",
                }
            )

    # 2) Diferencia de marcador extrema en la jornada
    for g in edition.get("games") or []:
        if not isinstance(g, dict):
            continue
        margin = abs(_safe_int(g.get("margin")))
        away = str(g.get("away") or "")
        home = str(g.get("home") or "")
        a_pts = _safe_int(g.get("away_score"))
        h_pts = _safe_int(g.get("home_score"))
        winner = away if a_pts > h_pts else home
        if margin >= 35:
            candidates.append(
                {
                    "kind": "game",
                    "label": "HISTÓRICO" if margin >= 45 else "ANOMALÍA",
                    "score": 80.0 + margin,
                    "hero": f"+{margin}",
                    "hero_sub": f"Margen final · {away} {a_pts}-{h_pts} {home}",
                    "title": f"{away} @ {home}",
                    "subtitle": f"Final {a_pts}-{h_pts} · Triunfo de {winner}",
                    "person_id": 0,
                    "team": winner,
                    "jersey": "",
                    "metrics": [
                        {"label": "Visitante", "value": f"{away} {a_pts}"},
                        {"label": "Local", "value": f"{home} {h_pts}"},
                        {"label": "Diferencia", "value": f"+{margin}"},
                        {"label": "TC visitante", "value": f"{g.get('away_fg_pct', '—')}%"},
                    ],
                    "headline": f"{winner} cierra el partido con una renta de {margin} puntos.",
                    "note": f"Marcador definitivo {away} {a_pts}-{h_pts} {home} en la jornada del {slate_date}.",
                }
            )

    if not candidates:
        return None

    best = max(candidates, key=lambda c: float(c["score"]))
    best["slate_date"] = str(edition.get("slate_date") or slate_date)
    lint_res = lint_text(f"{best['headline']} {best['note']}", label="historico", is_social=True)
    best["lint_ok"] = bool(lint_res.get("ok", True))
    return best


def main() -> int:
    parser = argparse.ArgumentParser(description="Evalúa si la jornada tiene un registro HISTÓRICO o ANOMALÍA.")
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD")
    parser.add_argument("--force-sample", action="store_true", help="Solo para pruebas locales: usa el mayor top_performance si no hay corte")
    args = parser.parse_args()

    day_dir = CONTENT_DIR / "nba" / args.date
    edition_path = day_dir / "edition.json"
    if not edition_path.is_file():
        print(f"ERROR: no existe {edition_path}", file=sys.stderr)
        return 1

    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    result = evaluate_historico(edition, args.date)

    if result is None and args.force_sample:
        pool = _candidate_pool(edition)
        if pool:
            top = max(pool, key=lambda x: _safe_float(x.get("game_score")))
            top_copy = dict(top)
            top_copy["game_score"] = max(43.0, _safe_float(top.get("game_score")))
            synth = dict(edition)
            synth["mvp"] = top_copy
            result = evaluate_historico(synth, args.date)

    out_dir = day_dir / "historico"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / "historico.json"
    out_txt = out_dir / "historico.txt"

    if result is None:
        out_json.write_text(json.dumps({"triggered": False, "slate_date": args.date}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"NO_TRIGGER: sin corte HISTÓRICO/ANOMALÍA en {args.date}.")
        return 0

    result["triggered"] = True
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    out_txt.write_text(f"EL ACTA · {result['label']}\n{result['headline']}\n{result['note']}\n", encoding="utf-8")
    print(f"OK HISTÓRICO/ANOMALÍA ({result['label']}): {result['title']} -> {result['hero']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
