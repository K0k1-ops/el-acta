from __future__ import annotations

import argparse
import json
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

from core.config import CONTENT_DIR, PALETTE, TIMEZONE_ES, TIMEZONE_NBA
from core.linter_es import lint_text
from core.verify import verify_text
from sports.nba.ingest import compute_standings, fetch_schedule, get_games_for_date

CANVAS_W = 1080
CANVAS_H = 1350

PAPER = PALETTE.get("paper", "#F6F2E9")
SURFACE = PALETTE.get("surface", "#EFE9DC")
CARD_BG = PALETTE.get("card", "#FBF9F4")
INK = PALETTE.get("ink", "#1A1917")
MUTED = PALETTE.get("muted", "#5C564E")
RULE = PALETTE.get("rule", "#D6CEBF")
ACCENT = PALETTE.get("accent", "#9E2A2B")
POSITIVE = PALETTE.get("positive", "#1F4D3A")
SHADOW = "#E2DACB"


def _find_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for family in candidates:
        try:
            proc = subprocess.run(
                ["fc-match", "-f", "%{file}", family],
                capture_output=True,
                text=True,
                timeout=3,
            )
            fpath = (proc.stdout or "").strip()
            if fpath and Path(fpath).is_file():
                return ImageFont.truetype(fpath, size=size)
        except Exception:
            continue
    font_root = Path("/usr/share/fonts")
    if font_root.exists():
        for family in candidates:
            key = family.lower().replace(" ", "").replace("-", "")
            for ext in ("*.ttf", "*.otf"):
                for p in font_root.rglob(ext):
                    stem = p.stem.lower().replace(" ", "").replace("-", "")
                    if key in stem:
                        try:
                            return ImageFont.truetype(str(p), size=size)
                        except Exception:
                            continue
    return ImageFont.load_default()


def _load_fonts() -> dict:
    serif_b = ["Liberation Serif:bold", "DejaVu Serif:bold", "Georgia:bold"]
    sans_b = ["Liberation Sans:bold", "DejaVu Sans:bold"]
    sans_r = ["Liberation Sans", "DejaVu Sans"]
    return {
        "eyebrow": _find_font(sans_b, 26),
        "date": _find_font(sans_r, 24),
        "kicker": _find_font(sans_b, 22),
        "title": _find_font(serif_b, 50),
        "subtitle": _find_font(sans_r, 25),
        "tri": _find_font(serif_b, 62),
        "meta": _find_font(sans_b, 22),
        "meta_r": _find_font(sans_r, 21),
        "row_b": _find_font(sans_b, 24),
        "row_r": _find_font(sans_r, 22),
        "row_sm_b": _find_font(sans_b, 20),
        "row_sm_r": _find_font(sans_r, 19),
        "footer": _find_font(sans_r, 22),
    }


def _check_qa(res: dict) -> tuple[bool, list[str]]:
    if not isinstance(res, dict):
        return bool(res), []
    issues = []
    for key in ("errors", "issues", "violations", "problems", "unverified"):
        val = res.get(key)
        if isinstance(val, list) and val:
            issues.extend(str(x) for x in val)
    if "passed" in res:
        return bool(res["passed"]), issues
    if "ok" in res:
        return bool(res["ok"]), issues
    if "all_passed" in res:
        return bool(res["all_passed"]), issues
    return len(issues) == 0, issues


def _fmt_diff(val: float | int | None) -> str:
    if val is None:
        return "-"
    num = float(val)
    sign = "+" if num > 0 else ""
    if num.is_integer():
        return f"{sign}{int(num)}"
    return f"{sign}{num:.1f}".replace(".", ",")


def _default_preview_date() -> date:
    return datetime.now(ZoneInfo(TIMEZONE_NBA)).date()


def build_preview_data(preview_date: date) -> dict:
    schedule, source = fetch_schedule()
    raw_games = get_games_for_date(schedule, preview_date)
    standings = compute_standings(schedule, slate_date=preview_date - timedelta(days=1))

    team_map: dict[str, dict] = {}
    for conf in ("east", "west"):
        for r in standings.get(conf) or []:
            team_map[str(r.get("tricode") or "")] = r

    tz_es = ZoneInfo(TIMEZONE_ES)
    items: list[dict] = []
    for g in raw_games:
        utc_raw = g.get("gameDateTimeUTC", "")
        tip_es = "Por confirmar"
        date_es = (preview_date + timedelta(days=1)).strftime("%d/%m")
        tz_label = "CET"
        hour_es = 25
        sort_key = utc_raw or "9999"
        if utc_raw:
            try:
                dt_es = datetime.fromisoformat(utc_raw.replace("Z", "+00:00")).astimezone(tz_es)
                tz_label = dt_es.strftime("%Z") or "CET"
                tip_es = dt_es.strftime(f"%H:%M {tz_label}")
                date_es = dt_es.strftime("%d/%m")
                hour_es = dt_es.hour
                sort_key = dt_es.isoformat()
            except ValueError:
                pass

        away = g.get("awayTeam") or {}
        home = g.get("homeTeam") or {}
        a_tri = str(away.get("teamTricode") or "")
        h_tri = str(home.get("teamTricode") or "")
        a_row = team_map.get(a_tri) or {}
        h_row = team_map.get(h_tri) or {}

        a_pct = float(a_row.get("pct") or 0.0)
        h_pct = float(h_row.get("pct") or 0.0)
        a_rank = int(a_row.get("rank") or 15)
        h_rank = int(h_row.get("rank") or 15)
        both_top6 = 12.0 if (a_rank <= 6 and h_rank <= 6) else 0.0
        early_bonus = 5.0 if (hour_es >= 18 or hour_es <= 2) else 0.0
        match_score = (a_pct + h_pct) * 50.0 + max(0, 15 - abs(a_rank - h_rank)) * 1.1 + both_top6 + early_bonus

        items.append({
            "game_id": str(g.get("gameId") or ""),
            "tipoff_cet": tip_es,
            "tz_label": tz_label,
            "date_es": date_es,
            "away": a_tri,
            "away_name": str(away.get("teamName") or a_tri),
            "away_record": f"{a_row.get('w', 0)}-{a_row.get('l', 0)}" if a_row else "-",
            "away_rank": a_rank if a_row else None,
            "away_diff": a_row.get("diff"),
            "away_l10": str(a_row.get("l10") or "-"),
            "away_streak": str(a_row.get("streak") or "-"),
            "home": h_tri,
            "home_name": str(home.get("teamName") or h_tri),
            "home_record": f"{h_row.get('w', 0)}-{h_row.get('l', 0)}" if h_row else "-",
            "home_rank": h_rank if h_row else None,
            "home_diff": h_row.get("diff"),
            "home_l10": str(h_row.get("l10") or "-"),
            "home_streak": str(h_row.get("streak") or "-"),
            "match_score": round(match_score, 2),
            "sort_key": sort_key,
        })

    items.sort(key=lambda x: (x["sort_key"], x["away"], x["home"]))
    featured = max(items, key=lambda x: x["match_score"]) if items else None
    tz_global = items[0]["tz_label"] if items else datetime.now(tz_es).strftime("%Z")

    return {
        "preview_date": preview_date.isoformat(),
        "display_date_es": items[0]["date_es"] if items else (preview_date + timedelta(days=1)).strftime("%d/%m"),
        "tz_label": tz_global,
        "source_mode": source,
        "games_count": len(items),
        "featured": featured,
        "games": items,
        "standings": standings,
    }



MONTHS_ES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}


def _date_long_es(iso_date: str, fallback: str = "") -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        if 1 <= m <= 12:
            return f"{d} de {MONTHS_ES[m]} de {y}"
    return fallback or iso_date


def build_previa_text(data: dict) -> str:
    feat = data["featured"]
    tz = data["tz_label"]
    first_iso = (data["games"][0].get("sort_key") or "")[:10] if data.get("games") else ""
    date_long = _date_long_es(first_iso, data["display_date_es"])
    lines = [
        f"EL ACTA · LA PREVIA ({tz})",
        f"Madrugada del {date_long} · {data['games_count']} partidos",
        "",
        f"Partido destacado: {feat['away']} @ {feat['home']} · {feat['date_es']} · {feat['tipoff_cet']}",
        (
            f"{feat['away']} ({feat['away_record']}, dif. {_fmt_diff(feat['away_diff'])}, "
            f"racha {feat['away_streak']}) ante {feat['home']} ({feat['home_record']}, "
            f"dif. {_fmt_diff(feat['home_diff'])}, racha {feat['home_streak']})."
        ),
        "",
        f"Agenda ({tz}):",
    ]
    for g in data["games"][:10]:
        lines.append(
            f"- {g['tipoff_cet']} · {g['away']} ({g['away_record']}) @ {g['home']} ({g['home_record']})"
        )
    if len(data["games"]) > 10:
        lines.append(f"... y {len(data['games']) - 10} partidos más en la tabla.")

    text = "\n".join(lines).strip()
    if len(text) > 950:
        text = text[:947].rstrip() + "…"
    return text


def render_previa_card(data: dict, out_path: Path) -> None:
    fonts = _load_fonts()
    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), PAPER)
    draw = ImageDraw.Draw(canvas)

    mx = 58
    inner_w = CANVAS_W - 2 * mx
    tz = data["tz_label"]
    feat = data["featured"]

    # Cabecera
    draw.rectangle((0, 0, CANVAS_W, 14), fill=ACCENT)
    draw.text((mx, 54), f"EL ACTA · LA PREVIA {tz}", font=fonts["eyebrow"], fill=ACCENT)
    d_lbl = f"Madrugada {data['display_date_es']}"
    dw = draw.textlength(d_lbl, font=fonts["date"])
    draw.text((CANVAS_W - mx - dw, 56), d_lbl, font=fonts["date"], fill=MUTED)
    draw.line((mx, 102, CANVAS_W - mx, 102), fill=RULE, width=2)

    draw.text((mx, 126), "PARTIDO DESTACADO DE LA MADRUGADA", font=fonts["kicker"], fill=POSITIVE)

    # Tarjeta duelo destacado
    cy0, cy1 = 166, 466
    draw.rounded_rectangle((mx + 8, cy0 + 10, CANVAS_W - mx + 8, cy1 + 10), radius=18, fill=SHADOW)
    draw.rounded_rectangle((mx, cy0, CANVAS_W - mx, cy1), radius=18, fill=CARD_BG, outline=RULE, width=2)

    mid_x = CANVAS_W // 2
    # Visitante (izquierda)
    a_col = mx + inner_w * 0.24
    aw = draw.textlength(feat["away"], font=fonts["tri"])
    draw.text((a_col - aw / 2, cy0 + 36), feat["away"], font=fonts["tri"], fill=INK)
    a_info1 = f"{feat['away_record']} · #{feat['away_rank']}" if feat["away_rank"] else feat["away_record"]
    ai1w = draw.textlength(a_info1, font=fonts["meta"])
    draw.text((a_col - ai1w / 2, cy0 + 114), a_info1, font=fonts["meta"], fill=INK)
    a_info2 = f"Dif. {_fmt_diff(feat['away_diff'])} · Últ.10 {feat['away_l10']} · {feat['away_streak']}"
    ai2w = draw.textlength(a_info2, font=fonts["meta_r"])
    draw.text((a_col - ai2w / 2, cy0 + 152), a_info2, font=fonts["meta_r"], fill=MUTED)

    # Centro: hora
    t_str = feat["tipoff_cet"]
    tw = draw.textlength(t_str, font=fonts["meta"])
    pill_w = max(164, int(tw) + 34)
    draw.rounded_rectangle((mid_x - pill_w / 2, cy0 + 62, mid_x + pill_w / 2, cy0 + 106), radius=22, fill=ACCENT)
    draw.text((mid_x - tw / 2, cy0 + 72), t_str, font=fonts["meta"], fill=CARD_BG)
    at_w = draw.textlength("@", font=fonts["meta"])
    draw.text((mid_x - at_w / 2, cy0 + 122), "@", font=fonts["meta"], fill=MUTED)

    # Local (derecha)
    h_col = mx + inner_w * 0.76
    hw = draw.textlength(feat["home"], font=fonts["tri"])
    draw.text((h_col - hw / 2, cy0 + 36), feat["home"], font=fonts["tri"], fill=INK)
    h_info1 = f"{feat['home_record']} · #{feat['home_rank']}" if feat["home_rank"] else feat["home_record"]
    hi1w = draw.textlength(h_info1, font=fonts["meta"])
    draw.text((h_col - hi1w / 2, cy0 + 114), h_info1, font=fonts["meta"], fill=INK)
    h_info2 = f"Dif. {_fmt_diff(feat['home_diff'])} · Últ.10 {feat['home_l10']} · {feat['home_streak']}"
    hi2w = draw.textlength(h_info2, font=fonts["meta_r"])
    draw.text((h_col - hi2w / 2, cy0 + 152), h_info2, font=fonts["meta_r"], fill=MUTED)

    # Línea de pie dentro del duelo
    draw.line((mx + 36, cy0 + 216, CANVAS_W - mx - 36, cy0 + 216), fill=RULE, width=2)
    fnote = f"Criterio de selección: balance combinado, proximidad en tabla y franja horaria ({feat['date_es']})"
    fnw = draw.textlength(fnote, font=fonts["meta_r"])
    draw.text((mid_x - fnw / 2, cy0 + 240), fnote, font=fonts["meta_r"], fill=MUTED)

    # Tabla agenda completa
    list_top = 508
    draw.text((mx, list_top), f"AGENDA COMPLETA · {data['games_count']} PARTIDOS ({tz})", font=fonts["kicker"], fill=INK)
    y = list_top + 42
    max_y = 1236
    games = data["games"]
    compact = len(games) > 10
    row_h = max(44, min(68, (max_y - y) // max(len(games), 1)))
    rf_b = fonts["row_sm_b"] if compact else fonts["row_b"]
    rf_r = fonts["row_sm_r"] if compact else fonts["row_r"]

    for idx, g in enumerate(games):
        if y + row_h > max_y + 12:
            break
        bg = CARD_BG if idx % 2 == 0 else SURFACE
        is_feat = g["game_id"] == feat["game_id"]
        draw.rounded_rectangle(
            (mx, y, CANVAS_W - mx, y + row_h - 6),
            radius=10,
            fill=bg,
            outline=ACCENT if is_feat else RULE,
            width=2 if is_feat else 1,
        )
        ty = y + (row_h - 6 - (21 if compact else 25)) // 2
        draw.text((mx + 18, ty), g["tipoff_cet"], font=rf_b, fill=ACCENT if is_feat else POSITIVE)
        pair_txt = f"{g['away']} ({g['away_record']})  @  {g['home']} ({g['home_record']})"
        draw.text((mx + 196, ty), pair_txt, font=rf_b, fill=INK)
        streak_txt = f"{g['away_streak']} / {g['home_streak']}"
        sw = draw.textlength(streak_txt, font=rf_r)
        draw.text((CANVAS_W - mx - 18 - sw, ty + 1), streak_txt, font=rf_r, fill=MUTED)
        y += row_h

    # Pie
    draw.line((mx, 1252, CANVAS_W - mx, 1252), fill=RULE, width=2)
    draw.text((mx, 1278), f"El Acta · Horarios convertidos a {TIMEZONE_ES} ({tz}) · Datos NBA", font=fonts["footer"], fill=MUTED)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)


def run_previa(preview_date: date) -> dict:
    data = build_preview_data(preview_date)
    out_dir = CONTENT_DIR / "nba" / "_previews" / preview_date.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)

    if data["games_count"] == 0:
        qa = {
            "slot": "previa",
            "slate_date": preview_date.isoformat(),
            "has_games": False,
            "all_passed": True,
            "issues": [],
        }
        (out_dir / "previa.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (out_dir / "qa_report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"[OMITIDO] Sin partidos NBA programados para {preview_date.isoformat()}.")
        return qa

    text = build_previa_text(data)
    synthetic_edition = {
        "slate_date": data["preview_date"],
        "games": [],
        "upcoming_cet": data["games"],
        "standings": data["standings"],
        "quinteto": [],
        "signals": [],
        "top_performances": [],
        "anomalies": [],
        "mvp": {},
        "runner_up": {},
    }
    lint_res = lint_text(text, label="previa", is_social=False)
    ver_res = verify_text(text, synthetic_edition, label="previa")
    lint_ok, lint_issues = _check_qa(lint_res)
    ver_ok, ver_issues = _check_qa(ver_res)

    qa = {
        "slot": "previa",
        "slate_date": preview_date.isoformat(),
        "has_games": True,
        "all_passed": bool(lint_ok and ver_ok),
        "lint": lint_res,
        "verify": ver_res,
        "issues": lint_issues + ver_issues,
    }

    (out_dir / "previa.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "previa.txt").write_text(text + "\n", encoding="utf-8")
    (out_dir / "qa_report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    render_previa_card(data, out_dir / "previa_card.png")

    feat = data["featured"]
    print(f"OK La previa ({preview_date.isoformat()}) -> {data['games_count']} partidos | Destacado: {feat['away']} @ {feat['home']} ({feat['tipoff_cet']})")
    print(f"QA all_passed: {qa['all_passed']}")
    if not qa["all_passed"]:
        print("QA detalle:", json.dumps(qa, ensure_ascii=False, indent=2))
    return qa


def main() -> int:
    parser = argparse.ArgumentParser(description="Generar La previa CET/CEST (tarjeta + agenda verificada).")
    parser.add_argument("--date", default="", help="Fecha ET YYYY-MM-DD (por defecto hoy en America/New_York)")
    args = parser.parse_args()

    target = date.fromisoformat(args.date.strip()) if args.date.strip() else _default_preview_date()
    qa = run_previa(target)
    return 0 if qa["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
