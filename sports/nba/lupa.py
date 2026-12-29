from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from core.config import (
    CONTENT_DIR,
    NBA_CREDITS_PATH,
    NBA_MEDIA_DIR,
    PALETTE,
    PHOTO_MODE,
)
from core.linter_es import lint_text
from core.verify import verify_text
from sports.nba.ingest import get_target_slate_date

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

FG_SPLIT_RE = re.compile(r"^(\d+)/(\d+)$")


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
        "title": _find_font(serif_b, 56),
        "subtitle": _find_font(sans_r, 29),
        "hero": _find_font(serif_b, 146),
        "hero_sub": _find_font(sans_b, 30),
        "stat_val": _find_font(serif_b, 52),
        "stat_lbl": _find_font(sans_b, 21),
        "body": _find_font(sans_r, 27),
        "dorsal": _find_font(serif_b, 76),
        "dorsal_sub": _find_font(sans_b, 22),
        "footer": _find_font(sans_r, 22),
    }


def _fmt_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _fmt_dec(val: float | int | None, dec: int = 1) -> str:
    if val is None:
        return "-"
    num = float(val)
    if num.is_integer():
        return str(int(num))
    return f"{num:.{dec}f}".replace(".", ",")


def _fmt_pm(val: int | float | None) -> str:
    if val is None:
        return "-"
    iv = int(round(float(val)))
    return f"+{iv}" if iv > 0 else str(iv)


def _parse_fg_attempts(player: dict) -> tuple[int, int]:
    if player.get("fgm") is not None and player.get("fga") is not None:
        return int(player["fgm"]), int(player["fga"])
    raw = str(player.get("fg") or "")
    m = FG_SPLIT_RE.match(raw.strip())
    if m:
        return int(m.group(1)), int(m.group(2))
    return 0, 0


def _check_qa(res: dict) -> tuple[bool, list[str]]:
    if not isinstance(res, dict):
        return bool(res), []
    issues = []
    for key in ("errors", "issues", "violations", "problems", "unverified", "warnings"):
        val = res.get(key)
        if key == "warnings":
            continue
        if isinstance(val, list) and val:
            issues.extend(str(x) for x in val)
    if "passed" in res:
        return bool(res["passed"]), issues
    if "ok" in res:
        return bool(res["ok"]), issues
    if "all_passed" in res:
        return bool(res["all_passed"]), issues
    return len(issues) == 0, issues


def _find_player_photo(edition_dir: Path, person_id: int | None) -> tuple[Path | None, str]:
    if not person_id or PHOTO_MODE == "dorsal":
        return None, ""
    credits = {}
    if NBA_CREDITS_PATH.exists():
        try:
            credits = json.loads(NBA_CREDITS_PATH.read_text(encoding="utf-8"))
        except Exception:
            credits = {}
    meta = credits.get(str(person_id)) if isinstance(credits, dict) else None
    credit_txt = ""
    fname = ""
    if isinstance(meta, dict):
        fname = str(meta.get("file") or "")
        author = str(meta.get("author") or "Wikimedia Commons")
        lic = str(meta.get("license") or "CC")
        credit_txt = f"Foto: {author} ({lic})"

    for base in (edition_dir / "assets", NBA_MEDIA_DIR / "players"):
        if not base.exists():
            continue
        if fname and (base / fname).is_file():
            return base / fname, credit_txt
        matches = sorted(base.glob(f"{person_id}_*"))
        if matches:
            return matches[0], credit_txt
    return None, ""


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 3) -> list[str]:
    words = (text or "").split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while len(last) > 3 and draw.textlength(last + "…", font=font) > max_w:
            last = last[:-1].rstrip()
        lines[-1] = last + "…"
    return lines


def select_angle(edition: dict) -> dict:
    games = edition.get("games") or []
    top_perfs = edition.get("top_performances") or []
    mvp = edition.get("mvp") if isinstance(edition.get("mvp"), dict) else {}
    standings = edition.get("standings") or {}

    # Mapa rápido de equipo -> clasificación y partido del día
    team_row: dict[str, dict] = {}
    for conf in ("east", "west"):
        for row in standings.get(conf) or []:
            team_row[str(row.get("tricode") or "")] = row

    team_game: dict[str, dict] = {}
    for g in games:
        team_game[str(g.get("away") or "")] = g
        team_game[str(g.get("home") or "")] = g

    candidates: list[dict] = []

    # 1. Eficiencia de tiro con volumen (>= 10 tiros y >= 68% TC)
    pool: dict[int, dict] = {}
    for p in top_perfs:
        pid = int(p.get("person_id") or 0)
        if pid:
            pool[pid] = dict(p)
    for g in games:
        score_line = f"{g.get('away_score')}-{g.get('home_score')}"
        for side, opp_side in (("away_top2", "home"), ("home_top2", "away")):
            for p in g.get(side) or []:
                pid = int(p.get("person_id") or 0)
                if not pid or pid in pool:
                    continue
                enriched = dict(p)
                enriched.setdefault("opp", g.get(opp_side))
                enriched.setdefault("score_line", score_line)
                enriched.setdefault("won", g.get("winner") == p.get("team"))
                pool[pid] = enriched

    best_eff = None
    for p in pool.values():
        fgm, fga = _parse_fg_attempts(p)
        fg_pct = p.get("fg_pct")
        if fga >= 10 and fg_pct is not None and float(fg_pct) >= 68.0:
            rank_score = float(fg_pct) + fga * 0.6 + int(p.get("pts") or 0) * 0.25
            if best_eff is None or rank_score > best_eff[0]:
                best_eff = (rank_score, p, fgm, fga)

    if best_eff is not None:
        _, p, fgm, fga = best_eff
        fg_pct_val = float(p.get("fg_pct") or 0)
        fg_txt = f"{fgm}/{fga}"
        pts = int(p.get("pts") or 0)
        reb = int(p.get("reb") or 0)
        ast = int(p.get("ast") or 0)
        pm = p.get("plus_minus")
        team = str(p.get("team") or "")
        opp = str(p.get("opp") or "")
        score_line = str(p.get("score_line") or "")
        g = team_game.get(team)
        if not score_line and g:
            score_line = f"{g.get('away_score')}-{g.get('home_score')}"
        if not opp and g:
            opp = str(g.get("home") if g.get("away") == team else g.get("away"))
        if opp and not score_line:
            line_matchup = f"{team} vs {opp}"
        elif opp:
            line_matchup = f"{team} vs {opp} ({score_line})"
        else:
            line_matchup = team

        candidates.append({
            "score": 82.0 + (fg_pct_val - 68.0) * 0.5 + min(fga - 10, 8) * 0.8,
            "kind": "efficiency",
            "kicker": "LA LUPA · EFICIENCIA DE TIRO",
            "title": str(p.get("name") or "Jugador"),
            "subtitle": line_matchup,
            "hero": f"{_fmt_dec(fg_pct_val)}%",
            "hero_sub": f"en tiros de campo ({fg_txt})",
            "metrics": [
                {"label": "PTS", "value": str(pts)},
                {"label": "REB", "value": str(reb)},
                {"label": "AST", "value": str(ast)},
                {"label": "+/-", "value": _fmt_pm(pm)},
            ],
            "note": f"Acierto de {fg_txt} en tiros de campo en {line_matchup}. Cierre en {pts} puntos, {reb} rebotes y {ast} asistencias, con {_fmt_pm(pm)} en pista.",
            "short_line": f"Con {fg_txt} en tiros de campo, {p.get('short_name') or p.get('name')} firmó {pts} puntos, {reb} rebotes y {ast} asistencias.",
            "person_id": int(p.get("person_id") or 0) or None,
            "team": team,
            "jersey": str(p.get("jersey") or ""),
            "bar_pct": max(0.0, min(100.0, fg_pct_val)),
            "bar_label": f"Acierto TC: {_fmt_dec(fg_pct_val)}% ({fg_txt})",
        })

    # 2. Final más ajustado (margen <= 4 puntos)
    if games:
        tight = min(games, key=lambda g: int(g.get("margin") if g.get("margin") is not None else 999))
        margin = int(tight.get("margin") if tight.get("margin") is not None else 999)
        if margin <= 4:
            away = str(tight.get("away") or "")
            home = str(tight.get("home") or "")
            a_sc = int(tight.get("away_score") or 0)
            h_sc = int(tight.get("home_score") or 0)
            winner = str(tight.get("winner") or (away if a_sc > h_sc else home))
            a_top = (tight.get("away_top2") or [{}])[0]
            h_top = (tight.get("home_top2") or [{}])[0]
            a_fg = tight.get("away_fg_pct")
            h_fg = tight.get("home_fg_pct")
            w_player = h_top if winner == home else a_top
            candidates.append({
                "score": 84.0 + (4 - margin) * 3.5,
                "kind": "tight_game",
                "kicker": "LA LUPA · FINAL AJUSTADO",
                "title": f"{away} @ {home}",
                "subtitle": f"Marcador final {a_sc}-{h_sc} · Gana {winner}",
                "hero": str(margin),
                "hero_sub": "punto de margen" if margin == 1 else "puntos de margen",
                "metrics": [
                    {"label": f"TC {away}", "value": f"{_fmt_dec(a_fg)}%"},
                    {"label": f"TC {home}", "value": f"{_fmt_dec(h_fg)}%"},
                    {"label": str(a_top.get("short_name") or away), "value": f"{a_top.get('pts', '-')}"},
                    {"label": str(h_top.get("short_name") or home), "value": f"{h_top.get('pts', '-')}"},
                ],
                "note": f"Duelo resuelto por {margin} puntos: {away} {a_sc}-{h_sc} {home}. {away} tiró {_fmt_dec(a_fg)}% y {home} {_fmt_dec(h_fg)}% en tiros de campo.",
                "short_line": f"{a_top.get('short_name') or away} anotó {a_top.get('pts', 0)} puntos y {h_top.get('short_name') or home} sumó {h_top.get('pts', 0)} puntos.",
                "person_id": int(w_player.get("person_id") or 0) or None,
                "team": winner,
                "jersey": str(w_player.get("jersey") or ""),
                "bar_pct": max(0.0, min(100.0, float(h_fg or 50.0))),
                "bar_label": f"Acierto TC ganador ({winner}): {_fmt_dec(h_fg if winner == home else a_fg)}%",
            })

    # 3. Racha activa entre equipos que jugaron esta jornada (>= 5 partidos)
    best_streak = None
    for tri in team_game:
        row = team_row.get(tri)
        if not row:
            continue
        raw_st = str(row.get("streak") or "")
        if len(raw_st) >= 2 and raw_st[0] in ("W", "L") and raw_st[1:].isdigit():
            slen = int(raw_st[1:])
            if slen >= 5 and (best_streak is None or slen > best_streak[0]):
                best_streak = (slen, row, team_game[tri])

    if best_streak is not None:
        slen, row, g = best_streak
        tri = str(row.get("tricode") or "")
        kind_lbl = "victorias" if str(row.get("streak", "")).startswith("W") else "derrotas"
        pct_num = float(row.get("pct") or 0.0) * 100.0
        candidates.append({
            "score": 76.0 + slen * 1.1,
            "kind": "streak",
            "kicker": "LA LUPA · RACHA ACTIVA",
            "title": f"{row.get('city', '')} {row.get('name', tri)}".strip(),
            "subtitle": f"Balance {row.get('w')}-{row.get('l')} · Puesto {row.get('rank')} ({'Este' if row.get('conf') == 'East' else 'Oeste'})",
            "hero": str(row.get("streak")),
            "hero_sub": f"{slen} {kind_lbl} seguidas",
            "metrics": [
                {"label": "BALANCE", "value": f"{row.get('w')}-{row.get('l')}"},
                {"label": "DIF.", "value": f"{'+' if float(row.get('diff') or 0) > 0 else ''}{_fmt_dec(row.get('diff'))}"},
                {"label": "ÚLT. 10", "value": str(row.get("l10") or "-")},
                {"label": "PUESTO", "value": f"#{row.get('rank')}"},
            ],
            "note": f"{tri} enlaza {row.get('streak')} con balance {row.get('w')}-{row.get('l')}, diferencial {'+' if float(row.get('diff') or 0) > 0 else ''}{_fmt_dec(row.get('diff'))} por partido y {row.get('l10')} en los diez últimos.",
            "short_line": f"Último resultado en la jornada: {g.get('away')} {g.get('away_score')}-{g.get('home_score')} {g.get('home')}.",
            "person_id": None,
            "team": tri,
            "jersey": str(row.get("streak")),
            "bar_pct": max(0.0, min(100.0, pct_num)),
            "bar_label": f"Porcentaje de victorias: {_fmt_dec(pct_num)}%",
        })

    # 4. Respaldo MVP
    if mvp:
        fgm, fga = _parse_fg_attempts(mvp)
        candidates.append({
            "score": 60.0,
            "kind": "mvp",
            "kicker": "LA LUPA · ACTUACIÓN DE LA NOCHE",
            "title": str(mvp.get("name") or "MVP"),
            "subtitle": f"{mvp.get('team')} vs {mvp.get('opp')} ({mvp.get('score_line')})",
            "hero": str(mvp.get("pts") or 0),
            "hero_sub": f"puntos ({fgm}/{fga} en TC)",
            "metrics": [
                {"label": "TC%", "value": f"{_fmt_dec(mvp.get('fg_pct'))}%"},
                {"label": "REB", "value": str(mvp.get("reb") or 0)},
                {"label": "AST", "value": str(mvp.get("ast") or 0)},
                {"label": "GMSC", "value": _fmt_dec(mvp.get("game_score"))},
            ],
            "note": f"{mvp.get('name')} cerró con {mvp.get('pts')} puntos, {mvp.get('reb')} rebotes y {mvp.get('ast')} asistencias en {mvp.get('minutes')} minutos ({fgm}/{fga} TC).",
            "short_line": f"Valoración de partido: {_fmt_dec(mvp.get('game_score'))} en {mvp.get('team')} vs {mvp.get('opp')}.",
            "person_id": int(mvp.get("person_id") or 0) or None,
            "team": str(mvp.get("team") or ""),
            "jersey": str(mvp.get("jersey") or ""),
            "bar_pct": max(0.0, min(100.0, float(mvp.get("fg_pct") or 50.0))),
            "bar_label": f"Acierto TC: {_fmt_dec(mvp.get('fg_pct'))}% ({fgm}/{fga})",
        })

    if not candidates:
        raise RuntimeError("No hay datos suficientes en edition.json para generar La lupa.")

    candidates.sort(key=lambda c: c["score"], reverse=True)
    chosen = candidates[0]
    chosen["date_es"] = _fmt_date_es(str(edition.get("slate_date") or ""))
    chosen["slate_date"] = str(edition.get("slate_date") or "")
    return chosen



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


def build_lupa_text(angle: dict) -> str:
    lines = [
        f"EL ACTA · {angle['kicker']}",
        f"Jornada {_date_long_es(angle.get('slate_date', ''), angle['date_es'])} · {angle['title']}",
        "",
        f"Dato central: {angle['hero']} {angle['hero_sub']}.",
        angle["note"],
        angle["short_line"],
    ]
    text = "\n".join(lines).strip()
    if len(text) > 950:
        text = text[:947].rstrip() + "…"
    return text


def render_lupa_card(angle: dict, edition_dir: Path, out_path: Path) -> None:
    fonts = _load_fonts()
    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), PAPER)
    draw = ImageDraw.Draw(canvas)

    mx = 64
    inner_w = CANVAS_W - 2 * mx

    # Banda superior y cabecera
    draw.rectangle((0, 0, CANVAS_W, 14), fill=ACCENT)
    draw.text((mx, 58), "EL ACTA · NBA", font=fonts["eyebrow"], fill=ACCENT)
    d_str = angle["date_es"]
    dw = draw.textlength(d_str, font=fonts["date"])
    draw.text((CANVAS_W - mx - dw, 60), d_str, font=fonts["date"], fill=MUTED)
    draw.line((mx, 108, CANVAS_W - mx, 108), fill=RULE, width=2)

    # Kicker
    draw.text((mx, 146), angle["kicker"], font=fonts["kicker"], fill=POSITIVE)

    # Foto circular o sello dorsal a la derecha
    photo_path, photo_credit = _find_player_photo(edition_dir, angle.get("person_id"))
    badge_size = 204
    bx = CANVAS_W - mx - badge_size
    by = 190
    if photo_path and photo_path.exists():
        with Image.open(photo_path) as im:
            rgb = im.convert("RGB")
            cropped = ImageOps.fit(rgb, (badge_size, badge_size), method=Image.Resampling.LANCZOS, centering=(0.5, 0.2))
        mask = Image.new("L", (badge_size, badge_size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, badge_size - 1, badge_size - 1), fill=255)
        draw.ellipse((bx - 4, by - 4, bx + badge_size + 4, by + badge_size + 4), fill=CARD_BG, outline=RULE, width=3)
        canvas.paste(cropped, (bx, by), mask)
    else:
        draw.rounded_rectangle((bx, by, bx + badge_size, by + badge_size), radius=24, fill=SURFACE, outline=RULE, width=3)
        d_txt = str(angle.get("jersey") or angle.get("team") or "NBA")
        if d_txt.isdigit():
            d_txt = f"#{d_txt}"
        tw = draw.textlength(d_txt, font=fonts["dorsal"])
        draw.text((bx + (badge_size - tw) / 2, by + 46), d_txt, font=fonts["dorsal"], fill=ACCENT)
        sub_txt = str(angle.get("team") or "EL ACTA")
        sw = draw.textlength(sub_txt, font=fonts["dorsal_sub"])
        draw.text((bx + (badge_size - sw) / 2, by + 144), sub_txt, font=fonts["dorsal_sub"], fill=MUTED)

    # Título y subtítulo a la izquierda
    title_w = inner_w - badge_size - 34
    t_lines = _wrap_text(draw, angle["title"], fonts["title"], title_w, max_lines=2)
    ty = 194
    for ln in t_lines:
        draw.text((mx, ty), ln, font=fonts["title"], fill=INK)
        ty += 64
    for ln in _wrap_text(draw, angle["subtitle"], fonts["subtitle"], title_w, max_lines=2):
        draw.text((mx, ty + 8), ln, font=fonts["subtitle"], fill=MUTED)
        ty += 38

    # Tarjeta central del dato héroe
    card_y0, card_y1 = 436, 756
    draw.rounded_rectangle((mx + 8, card_y0 + 10, CANVAS_W - mx + 8, card_y1 + 10), radius=18, fill=SHADOW)
    draw.rounded_rectangle((mx, card_y0, CANVAS_W - mx, card_y1), radius=18, fill=CARD_BG, outline=RULE, width=2)
    hero_txt = str(angle["hero"])
    hw = draw.textlength(hero_txt, font=fonts["hero"])
    draw.text(((CANVAS_W - hw) / 2, card_y0 + 36), hero_txt, font=fonts["hero"], fill=ACCENT)
    hs_txt = str(angle["hero_sub"])
    hsw = draw.textlength(hs_txt, font=fonts["hero_sub"])
    draw.text(((CANVAS_W - hsw) / 2, card_y0 + 210), hs_txt, font=fonts["hero_sub"], fill=INK)

    # Barra visual proporcional
    bar_x0 = mx + 58
    bar_w = inner_w - 116
    bar_y = card_y0 + 268
    draw.rounded_rectangle((bar_x0, bar_y, bar_x0 + bar_w, bar_y + 14), radius=7, fill=RULE)
    fill_w = max(18, int(bar_w * (float(angle.get("bar_pct") or 50.0) / 100.0)))
    draw.rounded_rectangle((bar_x0, bar_y, bar_x0 + fill_w, bar_y + 14), radius=7, fill=POSITIVE)
    bl = str(angle.get("bar_label") or "")
    blw = draw.textlength(bl, font=fonts["footer"])
    draw.text(((CANVAS_W - blw) / 2, bar_y + 22), bl, font=fonts["footer"], fill=MUTED)

    # Cuadrícula de 4 métricas de apoyo
    metrics = angle.get("metrics") or []
    if metrics:
        gap = 18
        cols = min(4, len(metrics))
        box_w = (inner_w - gap * (cols - 1)) // cols
        gy0, gy1 = 804, 944
        for idx, m in enumerate(metrics[:4]):
            bx0 = mx + idx * (box_w + gap)
            draw.rounded_rectangle((bx0, gy0, bx0 + box_w, gy1), radius=14, fill=SURFACE, outline=RULE, width=2)
            val_txt = str(m.get("value") or "-")
            vw = draw.textlength(val_txt, font=fonts["stat_val"])
            draw.text((bx0 + (box_w - vw) / 2, gy0 + 28), val_txt, font=fonts["stat_val"], fill=INK)
            lbl_txt = str(m.get("label") or "")
            lw = draw.textlength(lbl_txt, font=fonts["stat_lbl"])
            draw.text((bx0 + (box_w - lw) / 2, gy0 + 96), lbl_txt, font=fonts["stat_lbl"], fill=MUTED)

    # Bloque de contexto frío
    note_y = 994
    draw.line((mx, note_y, CANVAS_W - mx, note_y), fill=RULE, width=2)
    ny = note_y + 34
    for ln in _wrap_text(draw, angle["note"], fonts["body"], inner_w, max_lines=3):
        draw.text((mx, ny), ln, font=fonts["body"], fill=INK)
        ny += 38
    ny += 12
    for ln in _wrap_text(draw, angle["short_line"], fonts["body"], inner_w, max_lines=2):
        draw.text((mx, ny), ln, font=fonts["body"], fill=MUTED)
        ny += 36

    # Pie editorial y crédito de imagen
    draw.line((mx, 1248, CANVAS_W - mx, 1248), fill=RULE, width=2)
    foot_left = "El Acta · Datos verificados de box score oficial"
    draw.text((mx, 1272), foot_left, font=fonts["footer"], fill=MUTED)
    if photo_credit:
        cw = draw.textlength(photo_credit, font=fonts["footer"])
        if cw > inner_w - 40:
            photo_credit = photo_credit[:56].rstrip() + "…"
            cw = draw.textlength(photo_credit, font=fonts["footer"])
        draw.text((mx, 1304), photo_credit, font=fonts["footer"], fill=MUTED)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="PNG", optimize=True)


def run_lupa(slate_date: str) -> dict:
    edition_dir = CONTENT_DIR / "nba" / slate_date
    edition_path = edition_dir / "edition.json"
    if not edition_path.exists():
        raise FileNotFoundError(f"No existe {edition_path}. Ejecuta primero la edición diaria.")

    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    angle = select_angle(edition)
    text = build_lupa_text(angle)

    lint_res = lint_text(text, label="lupa", is_social=False)
    ver_res = verify_text(text, edition, label="lupa")
    lint_ok, lint_issues = _check_qa(lint_res)
    ver_ok, ver_issues = _check_qa(ver_res)

    qa = {
        "slot": "lupa",
        "slate_date": slate_date,
        "all_passed": bool(lint_ok and ver_ok),
        "lint": lint_res,
        "verify": ver_res,
        "issues": lint_issues + ver_issues,
    }

    out_dir = edition_dir / "lupa"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "lupa.txt").write_text(text + "\n", encoding="utf-8")
    (out_dir / "lupa.json").write_text(json.dumps(angle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "qa_report.json").write_text(json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    render_lupa_card(angle, edition_dir, out_dir / "lupa_card.png")

    print(f"OK La lupa ({slate_date}) -> {angle['kind']}: {angle['title']} ({angle['hero']} {angle['hero_sub']})")
    print(f"QA all_passed: {qa['all_passed']}")
    if not qa["all_passed"]:
        print("QA detalle:", json.dumps(qa, ensure_ascii=False, indent=2))
    return qa


def main() -> int:
    parser = argparse.ArgumentParser(description="Generar pieza de mediodía La lupa (tarjeta + texto verificado).")
    parser.add_argument("--date", default="", help="Fecha YYYY-MM-DD (por defecto la jornada de get_target_slate_date)")
    args = parser.parse_args()

    target = args.date.strip() or get_target_slate_date().isoformat()
    qa = run_lupa(target)
    return 0 if qa["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
