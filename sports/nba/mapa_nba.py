from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from core.config import CONTENT_DIR
from core.linter_es import lint_text

PYTHAG_EXP = 13.91

MESES_CORTO = [
    "", "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
]

QUADRANT_LABELS = {
    "elite": "Élite",
    "polvora": "Pólvora",
    "cerrojo": "Cerrojo",
    "obras": "En obras",
}

L10_RE = re.compile(r"^(\d+)-(\d+)$")
STREAK_RE = re.compile(r"^([WL])(\d+)$", re.IGNORECASE)


def _fmt_date_es(iso_date: str) -> str:
    y, m, d = iso_date.split("-")
    return f"{int(d)} {MESES_CORTO[int(m)]} {y}"


def _fmt_es(val: float, decimals: int = 1, signed: bool = False) -> str:
    s = f"{abs(val):.{decimals}f}".replace(".", ",")
    if val < 0 and float(f"{abs(val):.{decimals}f}") > 0:
        return f"−{s}"
    if signed and val > 0 and float(f"{abs(val):.{decimals}f}") > 0:
        return f"+{s}"
    return s


def _parse_l10(raw: str) -> tuple[int, int, bool]:
    m = L10_RE.fullmatch((raw or "").strip())
    if not m:
        return 0, 0, False
    return int(m.group(1)), int(m.group(2)), True


def _parse_streak(raw: str) -> tuple[str, int, int, str, bool]:
    m = STREAK_RE.fullmatch((raw or "").strip())
    if not m:
        return "", 0, 0, "—", False
    kind = m.group(1).upper()
    length = int(m.group(2))
    if kind == "W":
        return "W", length, length, f"V{length}", True
    return "L", length, -length, f"D{length}", True


def _quadrant(pf_pg: float, pa_pg: float, avg_ppg: float) -> str:
    good_off = pf_pg >= avg_ppg
    good_def = pa_pg <= avg_ppg
    if good_off and good_def:
        return "elite"
    if good_off and not good_def:
        return "polvora"
    if not good_off and good_def:
        return "cerrojo"
    return "obras"


def build_mapa_data(target_date: str, nba_root: Path | None = None) -> dict[str, Any]:
    root = nba_root or (CONTENT_DIR / "nba")
    ed_path = root / target_date / "edition.json"
    if not ed_path.is_file():
        raise FileNotFoundError(f"No existe {ed_path}")

    ed = json.loads(ed_path.read_text(encoding="utf-8"))
    st = ed.get("standings") or {}
    east_raw = st.get("east") or []
    west_raw = st.get("west") or []

    all_raw = [(r, "Este") for r in east_raw] + [(r, "Oeste") for r in west_raw]
    total_gp = sum(int(r.get("w", 0)) + int(r.get("l", 0)) for r, _ in all_raw)
    total_pf = sum(int(r.get("pts_for", 0)) for r, _ in all_raw)
    total_pa = sum(int(r.get("pts_against", 0)) for r, _ in all_raw)
    total_w = sum(int(r.get("w", 0)) for r, _ in all_raw)
    total_l = sum(int(r.get("l", 0)) for r, _ in all_raw)

    avg_ppg = (total_pf / total_gp) if total_gp else 115.0

    teams: list[dict[str, Any]] = []
    diff_errors: list[str] = []
    l10_ok = True
    streak_ok = True

    for row, conf_es in all_raw:
        tri = str(row.get("tricode") or "").upper()
        w = int(row.get("w", 0))
        l = int(row.get("l", 0))
        gp = w + l
        pf = int(row.get("pts_for", 0))
        pa = int(row.get("pts_against", 0))
        pf_pg = pf / gp if gp else 0.0
        pa_pg = pa / gp if gp else 0.0
        diff_calc = (pf - pa) / gp if gp else 0.0
        diff_raw = float(row.get("diff", diff_calc))
        if abs(diff_calc - diff_raw) > 0.15:
            diff_errors.append(f"{tri}: raw={diff_raw} calc={diff_calc:.2f}")

        if pf > 0 and pa > 0 and gp > 0:
            ratio = (pf / pa) ** PYTHAG_EXP
            exp_pct = ratio / (1.0 + ratio)
            exp_w = exp_pct * gp
        else:
            exp_pct = 0.0
            exp_w = 0.0
        luck = w - exp_w

        l10_raw = str(row.get("l10") or "")
        l10_w, l10_l, ok_l10 = _parse_l10(l10_raw)
        if not ok_l10:
            l10_ok = False

        st_raw = str(row.get("streak") or "")
        st_dir, st_len, st_signed, st_es, ok_st = _parse_streak(st_raw)
        if not ok_st:
            streak_ok = False

        qkey = _quadrant(pf_pg, pa_pg, avg_ppg)
        teams.append({
            "tricode": tri,
            "name": str(row.get("name") or tri),
            "city": str(row.get("city") or ""),
            "conf": conf_es,
            "rank": int(row.get("rank", 0)),
            "w": w,
            "l": l,
            "gp": gp,
            "record": f"{w}-{l}",
            "pct": round(float(row.get("pct", w / gp if gp else 0.0)), 3),
            "pts_for": pf,
            "pts_against": pa,
            "pf_pg": round(pf_pg, 1),
            "pa_pg": round(pa_pg, 1),
            "diff": round(diff_calc, 1),
            "exp_w": round(exp_w, 1),
            "luck": round(luck, 1),
            "l10": l10_raw,
            "l10_w": l10_w,
            "l10_l": l10_l,
            "streak_raw": st_raw,
            "streak_es": st_es,
            "streak_dir": st_dir,
            "streak_len": st_len,
            "streak_signed": st_signed,
            "quadrant": qkey,
            "quadrant_label": QUADRANT_LABELS[qkey],
            "gb": str(row.get("gb") or "—"),
        })

    teams.sort(key=lambda t: (-t["diff"], -t["pct"], t["tricode"]))

    quad_counts = {k: 0 for k in ("elite", "polvora", "cerrojo", "obras")}
    quad_examples: dict[str, list[str]] = {k: [] for k in ("elite", "polvora", "cerrojo", "obras")}
    for t in teams:
        qk = t["quadrant"]
        quad_counts[qk] += 1
        if len(quad_examples[qk]) < 4:
            quad_examples[qk].append(t["tricode"])

    conferences: dict[str, dict[str, Any]] = {}
    for cname in ("Este", "Oeste"):
        sub = [t for t in teams if t["conf"] == cname]
        cw = sum(t["w"] for t in sub)
        cl = sum(t["l"] for t in sub)
        cgp = sum(t["gp"] for t in sub)
        cpf = sum(t["pts_for"] for t in sub)
        cpa = sum(t["pts_against"] for t in sub)
        c_quads = {k: sum(1 for t in sub if t["quadrant"] == k) for k in ("elite", "polvora", "cerrojo", "obras")}
        conferences[cname] = {
            "teams": len(sub),
            "w": cw,
            "l": cl,
            "gp": cgp,
            "pct": round(cw / cgp, 3) if cgp else 0.0,
            "pf_pg": round(cpf / cgp, 1) if cgp else 0.0,
            "pa_pg": round(cpa / cgp, 1) if cgp else 0.0,
            "diff_pg": round((cpf - cpa) / cgp, 1) if cgp else 0.0,
            "quadrants": c_quads,
        }

    top_offense = sorted(teams, key=lambda t: (-t["pf_pg"], -t["diff"], t["tricode"]))[:3]
    top_defense = sorted(teams, key=lambda t: (t["pa_pg"], -t["diff"], t["tricode"]))[:3]
    overperformers = sorted(teams, key=lambda t: (-t["luck"], -t["w"], t["tricode"]))[:4]
    underperformers = sorted(teams, key=lambda t: (t["luck"], t["w"], t["tricode"]))[:4]
    hot_teams = sorted(teams, key=lambda t: (-t["l10_w"], -t["streak_signed"], -t["diff"], t["tricode"]))[:5]
    cold_teams = sorted(teams, key=lambda t: (t["l10_w"], t["streak_signed"], t["diff"], t["tricode"]))[:5]

    min_gp = min((t["gp"] for t in teams), default=0)
    max_gp = max((t["gp"] for t in teams), default=0)
    display_date = _fmt_date_es(target_date)

    best_off = top_offense[0] if top_offense else None
    best_def = top_defense[0] if top_defense else None
    top_over = overperformers[0] if overperformers else None
    top_under = underperformers[0] if underperformers else None

    headline = (
        f"Radiografía de los 30 equipos ({display_date}): "
        f"{quad_counts['elite']} en élite, {quad_counts['polvora']} de pólvora, "
        f"{quad_counts['cerrojo']} de cerrojo y {quad_counts['obras']} en obras."
    )

    west_c = conferences["Oeste"]
    east_c = conferences["Este"]
    lead_conf = "Oeste" if west_c["diff_pg"] >= east_c["diff_pg"] else "Este"
    trail_conf = "Este" if lead_conf == "Oeste" else "Oeste"
    lead_diff = _fmt_es(conferences[lead_conf]["diff_pg"], 1, signed=True)
    trail_diff = _fmt_es(conferences[trail_conf]["diff_pg"], 1, signed=True)

    note_parts = [
        f"La media NBA se sitúa en {_fmt_es(avg_ppg, 1)} puntos por equipo y partido (rango {min_gp}–{max_gp} PJ).",
    ]
    if best_off and best_def:
        note_parts.append(
            f"Mejor ataque: {best_off['tricode']} ({_fmt_es(best_off['pf_pg'], 1)} pts). "
            f"Mejor defensa: {best_def['tricode']} ({_fmt_es(best_def['pa_pg'], 1)} encajados)."
        )
    if top_over and top_under:
        note_parts.append(
            f"Mayor brecha frente a su margen: {top_over['tricode']} ({_fmt_es(top_over['luck'], 1, signed=True)} V) "
            f"y {top_under['tricode']} ({_fmt_es(top_under['luck'], 1, signed=True)} V)."
        )
    note_parts.append(
        f"Por conferencia, el {lead_conf} domina en diferencial ({lead_diff} frente a {trail_diff} del {trail_conf})."
    )
    note = " ".join(note_parts)

    lint_res = lint_text(f"{headline} {note}", label="mapa", is_social=True)
    if isinstance(lint_res, dict):
        lint_ok = bool(lint_res.get("passed", len(lint_res.get("errors", [])) == 0))
        lint_info: Any = lint_res
    else:
        lint_ok = bool(getattr(lint_res, "passed", True))
        lint_info = {"repr": repr(lint_res)}

    qa_checks = {
        "teams_count_30": len(east_raw) == 15 and len(west_raw) == 15 and len(teams) == 30,
        "diff_math_ok": len(diff_errors) == 0,
        "league_balance_ok": (total_w == total_l) and (total_pf == total_pa),
        "l10_streak_ok": l10_ok and streak_ok,
        "lint_ok": lint_ok,
    }
    qa_report = {
        "date": target_date,
        "all_passed": all(qa_checks.values()),
        "checks": qa_checks,
        "diff_errors": diff_errors,
        "totals": {"w": total_w, "l": total_l, "pf": total_pf, "pa": total_pa, "gp": total_gp},
        "lint": lint_info,
    }

    payload: dict[str, Any] = {
        "brand": "El Acta",
        "sport": "nba",
        "slot": "mapa",
        "date": target_date,
        "display_date_es": display_date,
        "pythag_exp": PYTHAG_EXP,
        "avg_ppg": round(avg_ppg, 1),
        "min_gp": min_gp,
        "max_gp": max_gp,
        "quadrant_counts": quad_counts,
        "quadrant_examples": quad_examples,
        "conferences": conferences,
        "top_offense": top_offense,
        "top_defense": top_defense,
        "overperformers": overperformers,
        "underperformers": underperformers,
        "hot_teams": hot_teams,
        "cold_teams": cold_teams,
        "teams": teams,
        "headline": headline,
        "note": note,
        "qa_passed": qa_report["all_passed"],
    }
    return {"mapa": payload, "qa": qa_report}


def write_mapa(target_date: str, nba_root: Path | None = None) -> Path:
    root = nba_root or (CONTENT_DIR / "nba")
    res = build_mapa_data(target_date, nba_root=root)
    payload = res["mapa"]
    qa = res["qa"]

    out_dir = root / "_mapa" / target_date
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "mapa.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (out_dir / "qa_report.json").write_text(
        json.dumps(qa, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    lines = [
        f"EL ACTA · EL MAPA NBA ({payload['display_date_es']})",
        f"30 equipos · media {_fmt_es(payload['avg_ppg'], 1)} pts · {payload['min_gp']}–{payload['max_gp']} PJ",
        "",
        payload["headline"],
        payload["note"],
    ]
    if payload["top_offense"] and payload["top_defense"]:
        lines.append("")
        lines.append(
            "Ataque líder: " + ", ".join(f"{t['tricode']} ({_fmt_es(t['pf_pg'], 1)})" for t in payload["top_offense"])
        )
        lines.append(
            "Defensa líder: " + ", ".join(f"{t['tricode']} ({_fmt_es(t['pa_pg'], 1)})" for t in payload["top_defense"])
        )
    (out_dir / "mapa.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera el mapa NBA determinista (ataque vs defensa, 30 equipos).")
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD de edition.json")
    args = parser.parse_args()

    out_dir = write_mapa(args.date)
    qa = json.loads((out_dir / "qa_report.json").read_text(encoding="utf-8"))
    m = json.loads((out_dir / "mapa.json").read_text(encoding="utf-8"))
    print(f"OK El Mapa NBA -> {out_dir}")
    print(f"Fecha: {m['display_date_es']} | media={m['avg_ppg']} | cuadrantes={m['quadrant_counts']} | qa_all_passed={qa['all_passed']}")
    print("Headline:", m["headline"])
    print("QA checks:", qa["checks"])
    if not qa["all_passed"]:
        print("QA detalle:", json.dumps(qa, ensure_ascii=False, indent=2))
    return 0 if qa["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
