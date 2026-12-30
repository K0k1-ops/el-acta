from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.config import CONTENT_DIR, PALETTE, PHOTO_MODE

CANVAS_W = 1080
CANVAS_H = 1920

PAPER = PALETTE.get("paper", "#F6F2E9")
CARD_BG = PALETTE.get("card", "#FBF8F2")
INK = PALETTE.get("ink", "#181615")
MUTED = PALETTE.get("muted", "#6B655D")
ACCENT = PALETTE.get("accent", "#B33A22")
LINE = PALETTE.get("line", "#D8D0C2")
SHADOW = "#E5DDD0"
SOFT_BG = "#EFE9DD"
HIGHLIGHT_BG = "#F3EAE2"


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


SERIF_BOLD = ["Liberation Serif:bold", "DejaVu Serif:bold", "Georgia:bold"]
SANS_BOLD = ["Liberation Sans:bold", "DejaVu Sans:bold", "Inter:bold"]
SANS_REG = ["Liberation Sans", "DejaVu Sans", "Inter"]


def _load_fonts() -> dict[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    return {
        "eyebrow": _find_font(SANS_BOLD, 28),
        "date": _find_font(SANS_REG, 26),
        "title": _find_font(SERIF_BOLD, 52),
        "pill": _find_font(SANS_BOLD, 24),
        "caption": _find_font(SANS_BOLD, 29),
        "footer": _find_font(SANS_REG, 23),
        "kicker": _find_font(SANS_BOLD, 23),
        "subtitle": _find_font(SANS_BOLD, 34),
        "hero_sub": _find_font(SANS_BOLD, 36),
        "body": _find_font(SANS_REG, 33),
        "body_bold": _find_font(SANS_BOLD, 31),
        "stat_lbl": _find_font(SANS_BOLD, 26),
        "row_time": _find_font(SANS_BOLD, 26),
        "row_main": _find_font(SANS_BOLD, 33),
        "row_meta": _find_font(SANS_REG, 25),
        "team_name": _find_font(SANS_REG, 30),
        "small_bold": _find_font(SANS_BOLD, 22),
    }


def _shrink_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    candidates: list[str],
    start_size: int,
    min_size: int,
    max_w: int,
):
    txt = " ".join((text or "").split())
    size = start_size
    font = _find_font(candidates, size)
    while size > min_size and draw.textlength(txt, font=font) > max_w:
        size -= 4
        font = _find_font(candidates, size)
    return font


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    txt = " ".join((text or "").split())
    if not txt:
        return ""
    if draw.textlength(txt, font=font) <= max_w:
        return txt
    while len(txt) > 3 and draw.textlength(txt + "…", font=font) > max_w:
        txt = txt[:-1].rstrip()
    return txt + "…"


def _wrap_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font,
    max_w: int,
    max_lines: int | None = None,
) -> list[str]:
    words = " ".join((text or "").split()).split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for word in words:
        cand = f"{cur} {word}".strip() if cur else word
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                if max_lines and len(lines) >= max_lines:
                    lines[-1] = _fit_text(draw, lines[-1] + " " + word, font, max_w)
                    return lines
            cur = _fit_text(draw, word, font, max_w)
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        trimmed = lines[:max_lines]
        trimmed[-1] = _fit_text(draw, trimmed[-1] + "…", font, max_w)
        return trimmed
    return lines


def _format_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _fmt_diff(val) -> str:
    if val is None or isinstance(val, bool):
        return ""
    try:
        num = float(val)
    except (TypeError, ValueError):
        return str(val)
    return f"{num:+.1f}".replace(".", ",")


def _draw_centered_text(draw: ImageDraw.ImageDraw, cx: float, y: float, text: str, font, fill: str) -> None:
    tw = draw.textlength(text, font=font)
    draw.text((cx - tw / 2, y), text, font=font, fill=fill)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    cx: float,
    y0: float,
    text: str,
    font,
    fill: str = SOFT_BG,
    outline: str = LINE,
    text_fill: str = INK,
    pad_x: int = 24,
    height: int = 48,
) -> tuple[int, int, int, int]:
    tw = draw.textlength(text, font=font)
    pw = int(tw) + 2 * pad_x
    x0 = int(cx - pw / 2)
    x1 = x0 + pw
    y1 = int(y0 + height)
    draw.rounded_rectangle((x0, int(y0), x1, y1), radius=height // 2, fill=fill, outline=outline, width=2)
    bbox = draw.textbbox((0, 0), text, font=font)
    th = bbox[3] - bbox[1]
    ty = y0 + (height - th) / 2 - bbox[1]
    draw.text((cx - tw / 2, ty), text, font=font, fill=text_fill)
    return (x0, int(y0), x1, y1)


def _new_chrome(
    eyebrow: str,
    date_label: str,
    title: str,
    caption: str,
    idx: int,
    total: int,
    fonts: dict,
) -> tuple[Image.Image, ImageDraw.ImageDraw, int, int]:
    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), PAPER)
    draw = ImageDraw.Draw(canvas)

    margin_x = 52
    inner_w = CANVAS_W - 2 * margin_x

    draw.rectangle((0, 0, CANVAS_W, 12), fill=ACCENT)
    draw.text((margin_x, 58), eyebrow, font=fonts["eyebrow"], fill=ACCENT)

    date_w = draw.textlength(date_label, font=fonts["date"])
    draw.text((CANVAS_W - margin_x - date_w, 60), date_label, font=fonts["date"], fill=MUTED)
    draw.line((margin_x, 108, CANVAS_W - margin_x, 108), fill=LINE, width=2)

    pill_text = f"{idx} / {total}"
    pill_w = int(draw.textlength(pill_text, font=fonts["pill"])) + 34
    pill_h = 44
    pill_x0 = CANVAS_W - margin_x - pill_w
    pill_y0 = 138
    draw.rounded_rectangle(
        (pill_x0, pill_y0, pill_x0 + pill_w, pill_y0 + pill_h),
        radius=22,
        fill=CARD_BG,
        outline=LINE,
        width=2,
    )
    tw = draw.textlength(pill_text, font=fonts["pill"])
    draw.text((pill_x0 + (pill_w - tw) / 2, pill_y0 + 9), pill_text, font=fonts["pill"], fill=INK)

    title_fit = _fit_text(draw, title, fonts["title"], inner_w - pill_w - 24)
    draw.text((margin_x, 128), title_fit, font=fonts["title"], fill=INK)

    # Zona inferior segura para Shorts / Reels / TikTok
    bar_y = 1564
    bar_h = 8
    draw.rounded_rectangle((margin_x, bar_y, margin_x + inner_w, bar_y + bar_h), radius=4, fill=LINE)
    prog_w = max(24, int(inner_w * (idx / max(1, total))))
    draw.rounded_rectangle((margin_x, bar_y, margin_x + prog_w, bar_y + bar_h), radius=4, fill=ACCENT)

    cap_fit = _fit_text(draw, caption, fonts["caption"], inner_w)
    _draw_centered_text(draw, CANVAS_W / 2, 1602, cap_fit, fonts["caption"], INK)

    credit_tail = " · Retratos CC/Wikimedia" if PHOTO_MODE == "wikimedia" else ""
    footer = f"El Acta · Datos NBA{credit_tail}"
    foot_fit = _fit_text(draw, footer, fonts["footer"], inner_w)
    _draw_centered_text(draw, CANVAS_W / 2, 1660, foot_fit, fonts["footer"], MUTED)

    return canvas, draw, margin_x, inner_w


def _draw_shadow_card(
    draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, accent_top: bool = True
) -> None:
    draw.rectangle((x0 + 8, y0 + 10, x1 + 8, y1 + 10), fill=SHADOW)
    draw.rectangle((x0, y0, x1, y1), fill=CARD_BG, outline=LINE, width=2)
    if accent_top:
        draw.rectangle((x0, y0, x1, y0 + 8), fill=ACCENT)


def _render_card_frame(
    eyebrow: str,
    date_label: str,
    title: str,
    caption: str,
    card_path: Path,
    idx: int,
    total: int,
    fonts: dict,
    out_path: Path,
) -> None:
    canvas, draw, margin_x, inner_w = _new_chrome(
        eyebrow, date_label, title, caption, idx, total, fonts
    )
    stage_x, stage_y = margin_x, 224
    stage_w, stage_h = inner_w, 1288
    with Image.open(card_path) as im:
        card = im.convert("RGB")
        sw, sh = card.size
        scale = min((stage_w - 16) / sw, (stage_h - 16) / sh)
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        resized = card.resize((nw, nh), Image.Resampling.LANCZOS)

    fx = stage_x + (stage_w - nw) // 2
    fy = stage_y + (stage_h - nh) // 2
    draw.rectangle((fx + 8, fy + 10, fx + nw + 8, fy + nh + 10), fill=SHADOW)
    draw.rectangle((fx - 2, fy - 2, fx + nw + 2, fy + nh + 2), fill=CARD_BG, outline=LINE, width=2)
    canvas.paste(resized, (fx, fy))
    canvas.save(out_path, format="PNG", optimize=True)


# ---------- LA LUPA ----------

def _parse_bar_pct(val) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return max(0.0, min(100.0, float(val)))
    s = str(val).strip().rstrip("%").replace(",", ".")
    try:
        return max(0.0, min(100.0, float(s)))
    except ValueError:
        return None


def _render_lupa_hero(
    lupa: dict, date_label: str, idx: int, total: int, fonts: dict, out_path: Path
) -> None:
    title = str(lupa.get("title") or "La lupa")
    subtitle = str(lupa.get("subtitle") or "")
    kicker = str(lupa.get("kicker") or "LA LUPA · DATO DEL DÍA")
    hero = str(lupa.get("hero") or "").strip()
    hero_sub = str(lupa.get("hero_sub") or "").strip()
    bar_pct = _parse_bar_pct(lupa.get("bar_pct"))
    bar_label = str(lupa.get("bar_label") or "").strip()
    short_line = str(lupa.get("short_line") or subtitle)
    team = str(lupa.get("team") or "").strip()
    jersey = str(lupa.get("jersey") or "").strip()

    canvas, draw, margin_x, inner_w = _new_chrome(
        "EL ACTA · LA LUPA", date_label, title, subtitle or short_line, idx, total, fonts
    )

    x0, y0, x1, y1 = margin_x, 260, CANVAS_W - margin_x, 1468
    _draw_shadow_card(draw, x0, y0, x1, y1, accent_top=True)
    cx = CANVAS_W / 2
    card_inner_w = inner_w - 88

    if team or jersey:
        chip = " · ".join(p for p in (team, f"#{jersey}" if jersey else "") if p)
        chip_w = int(draw.textlength(chip, font=fonts["small_bold"])) + 36
        draw.rounded_rectangle(
            (x0 + 44, y0 + 36, x0 + 44 + chip_w, y0 + 80),
            radius=22,
            fill=INK,
        )
        draw.text((x0 + 62, y0 + 46), chip, font=fonts["small_bold"], fill=PAPER)

    kicker_fit = _fit_text(draw, kicker, fonts["kicker"], card_inner_w - 40)
    _draw_pill(
        draw, cx, y0 + 130, kicker_fit, fonts["kicker"],
        fill=HIGHLIGHT_BG, outline=ACCENT, text_fill=ACCENT, pad_x=28, height=50,
    )

    if subtitle:
        sub_fit = _fit_text(draw, subtitle, fonts["subtitle"], card_inner_w)
        _draw_centered_text(draw, cx, y0 + 224, sub_fit, fonts["subtitle"], MUTED)

    if hero:
        hero_font = _shrink_font(draw, hero, SERIF_BOLD, 176, 84, card_inner_w)
        bbox = draw.textbbox((0, 0), hero, font=hero_font)
        hh = bbox[3] - bbox[1]
        hy = y0 + 330 + (220 - hh) / 2 - bbox[1]
        _draw_centered_text(draw, cx, hy, hero, hero_font, ACCENT)

    if hero_sub:
        hlines = _wrap_lines(draw, hero_sub, fonts["hero_sub"], card_inner_w, max_lines=2)
        yy = y0 + 572
        for ln in hlines:
            _draw_centered_text(draw, cx, yy, ln, fonts["hero_sub"], INK)
            yy += 48

    if bar_pct is not None:
        bx0, bx1 = x0 + 72, x1 - 72
        by0, bh = y0 + 736, 36
        draw.rounded_rectangle((bx0, by0, bx1, by0 + bh), radius=18, fill=LINE)
        fill_w = max(36, int((bx1 - bx0) * (bar_pct / 100.0)))
        draw.rounded_rectangle((bx0, by0, bx0 + fill_w, by0 + bh), radius=18, fill=ACCENT)
        if bar_label:
            lbl_fit = _fit_text(draw, bar_label, fonts["body_bold"], card_inner_w)
            _draw_centered_text(draw, cx, by0 + 58, lbl_fit, fonts["body_bold"], MUTED)

    draw.line((x0 + 72, y0 + 894, x1 - 72, y0 + 894), fill=LINE, width=2)
    slines = _wrap_lines(draw, short_line, fonts["body"], card_inner_w, max_lines=4)
    sy = y0 + 942
    for ln in slines:
        _draw_centered_text(draw, cx, sy, ln, fonts["body"], INK)
        sy += 48

    canvas.save(out_path, format="PNG", optimize=True)


def _render_lupa_metrics(
    lupa: dict, date_label: str, idx: int, total: int, fonts: dict, out_path: Path
) -> None:
    title = str(lupa.get("title") or "La lupa")
    subtitle = str(lupa.get("subtitle") or "")
    metrics = [m for m in (lupa.get("metrics") or []) if isinstance(m, dict)][:4]
    note = str(lupa.get("note") or lupa.get("short_line") or "").strip()
    short_line = str(lupa.get("short_line") or subtitle)

    canvas, draw, margin_x, inner_w = _new_chrome(
        "EL ACTA · LA LUPA", date_label, "Línea completa", short_line, idx, total, fonts
    )

    sub_text = " · ".join(p for p in (title, subtitle) if p)
    if sub_text:
        sub_fit = _fit_text(draw, sub_text, fonts["subtitle"], inner_w)
        draw.text((margin_x, 228), sub_fit, font=fonts["subtitle"], fill=MUTED)

    if metrics:
        gap = 28
        cols = 2
        rows = 2 if len(metrics) > 2 else 1
        box_w = (inner_w - gap) // cols
        box_h = 340 if rows == 2 else 460
        start_y = 304 if rows == 2 else 400
        for i, m in enumerate(metrics):
            r, c = divmod(i, cols)
            bx0 = margin_x + c * (box_w + gap)
            by0 = start_y + r * (box_h + gap)
            _draw_shadow_card(draw, bx0, by0, bx0 + box_w, by0 + box_h, accent_top=True)
            lbl = str(m.get("label") or "").upper()
            val = str(m.get("value") or "-")
            bcx = bx0 + box_w / 2
            _draw_centered_text(draw, bcx, by0 + 54, lbl, fonts["stat_lbl"], MUTED)
            vfont = _shrink_font(draw, val, SERIF_BOLD, 118, 60, box_w - 48)
            bbox = draw.textbbox((0, 0), val, font=vfont)
            vh = bbox[3] - bbox[1]
            vy = by0 + 114 + (box_h - 150 - vh) / 2 - bbox[1]
            _draw_centered_text(draw, bcx, vy, val, vfont, INK)

    note_y0 = 1054
    note_y1 = 1468
    _draw_shadow_card(draw, margin_x, note_y0, CANVAS_W - margin_x, note_y1, accent_top=False)
    draw.rectangle((margin_x, note_y0, margin_x + 8, note_y1), fill=ACCENT)
    draw.text((margin_x + 44, note_y0 + 38), "LECTURA DEL DATO", font=fonts["kicker"], fill=ACCENT)
    nlines = _wrap_lines(draw, note, fonts["body"], inner_w - 88, max_lines=5)
    ny = note_y0 + 96
    for ln in nlines:
        draw.text((margin_x + 44, ny), ln, font=fonts["body"], fill=INK)
        ny += 52

    canvas.save(out_path, format="PNG", optimize=True)


# ---------- LA PREVIA ----------

def _render_previa_featured(
    previa: dict, featured: dict, date_label: str, idx: int, total: int, fonts: dict, out_path: Path
) -> None:
    tz_label = str(previa.get("tz_label") or "CET")
    games_count = int(previa.get("games_count") or len(previa.get("games") or []))
    away = str(featured.get("away") or "VIS")
    home = str(featured.get("home") or "LOC")
    away_name = str(featured.get("away_name") or "")
    home_name = str(featured.get("home_name") or "")
    tipoff = str(featured.get("tipoff_cet") or "").strip()
    game_date = str(featured.get("date_es") or "").strip()
    away_rec = str(featured.get("away_record") or "").strip()
    home_rec = str(featured.get("home_record") or "").strip()

    caption = f"{away} ({away_rec}) @ {home} ({home_rec}) · {tipoff}" if (away_rec and home_rec) else f"{away} @ {home} · {tipoff}"
    canvas, draw, margin_x, inner_w = _new_chrome(
        f"EL ACTA · LA PREVIA ({tz_label})", date_label, "Partido destacado", caption, idx, total, fonts
    )
    cx = CANVAS_W / 2

    cnt_lbl = f"{games_count} partido en la agenda" if games_count == 1 else f"{games_count} partidos en la agenda"
    _draw_pill(
        draw, cx, 238, cnt_lbl, fonts["kicker"],
        fill=HIGHLIGHT_BG, outline=ACCENT, text_fill=ACCENT, pad_x=28, height=48,
    )

    x0, y0, x1, y1 = margin_x, 318, CANVAS_W - margin_x, 1474
    _draw_shadow_card(draw, x0, y0, x1, y1, accent_top=True)

    tip_pill = " · ".join(p for p in (game_date, tipoff) if p)
    if tip_pill:
        _draw_pill(
            draw, cx, y0 + 44, tip_pill, fonts["row_time"],
            fill=INK, outline=INK, text_fill=PAPER, pad_x=28, height=52,
        )

    left_cx = x0 + inner_w * 0.24
    right_cx = x0 + inner_w * 0.76
    code_font_l = _shrink_font(draw, away, SERIF_BOLD, 114, 72, int(inner_w * 0.36))
    code_font_r = _shrink_font(draw, home, SERIF_BOLD, 114, 72, int(inner_w * 0.36))
    _draw_centered_text(draw, left_cx, y0 + 140, away, code_font_l, INK)
    _draw_centered_text(draw, cx, y0 + 166, "@", _find_font(SERIF_BOLD, 62), ACCENT)
    _draw_centered_text(draw, right_cx, y0 + 140, home, code_font_r, INK)

    if away_name:
        _draw_centered_text(draw, left_cx, y0 + 280, _fit_text(draw, away_name, fonts["team_name"], 320), fonts["team_name"], MUTED)
    if home_name:
        _draw_centered_text(draw, right_cx, y0 + 280, _fit_text(draw, home_name, fonts["team_name"], 320), fonts["team_name"], MUTED)

    draw.line((x0 + 56, y0 + 362, x1 - 56, y0 + 362), fill=LINE, width=2)

    raw_rows = [
        ("RÉCORD", away_rec, home_rec),
        (
            "PUESTO",
            f"#{featured['away_rank']}" if featured.get("away_rank") is not None else "",
            f"#{featured['home_rank']}" if featured.get("home_rank") is not None else "",
        ),
        ("DIFERENCIAL", _fmt_diff(featured.get("away_diff")), _fmt_diff(featured.get("home_diff"))),
        ("ÚLTIMOS 10", str(featured.get("away_l10") or ""), str(featured.get("home_l10") or "")),
        ("RACHA", str(featured.get("away_streak") or ""), str(featured.get("home_streak") or "")),
    ]
    rows = [(lbl, lv, rv) for (lbl, lv, rv) in raw_rows if lv or rv]

    val_font = _find_font(SERIF_BOLD, 48)
    row_h = min(132, (y1 - (y0 + 396) - 36) // max(1, len(rows)))
    ry = y0 + 404
    for r_i, (lbl, lv, rv) in enumerate(rows):
        mid_y = ry + row_h / 2
        _draw_centered_text(draw, left_cx, mid_y - 26, lv or "—", val_font, INK)
        _draw_centered_text(draw, cx, mid_y - 14, lbl, fonts["stat_lbl"], MUTED)
        _draw_centered_text(draw, right_cx, mid_y - 26, rv or "—", val_font, INK)
        if r_i < len(rows) - 1:
            draw.line((x0 + 72, ry + row_h, x1 - 72, ry + row_h), fill=LINE, width=2)
        ry += row_h

    canvas.save(out_path, format="PNG", optimize=True)


def _render_previa_agenda(
    previa: dict,
    chunk: list[dict],
    featured_id: str,
    title: str,
    date_label: str,
    idx: int,
    total: int,
    fonts: dict,
    out_path: Path,
) -> None:
    tz_label = str(previa.get("tz_label") or "CET")
    games_count = int(previa.get("games_count") or len(previa.get("games") or []))
    caption = f"{games_count} partidos · Horarios oficiales en {tz_label}"
    canvas, draw, margin_x, inner_w = _new_chrome(
        f"EL ACTA · LA PREVIA ({tz_label})", date_label, title, caption, idx, total, fonts
    )

    x0, y0, x1, y1 = margin_x, 238, CANVAS_W - margin_x, 1488
    _draw_shadow_card(draw, x0, y0, x1, y1, accent_top=True)

    pad_y = 28
    avail_h = (y1 - y0) - 2 * pad_y - 8
    row_h = min(132, max(84, avail_h // max(1, len(chunk))))
    total_rows_h = row_h * len(chunk)
    ry = y0 + 8 + pad_y + (avail_h - total_rows_h) // 2

    for r_i, g in enumerate(chunk):
        is_feat = bool(featured_id and str(g.get("game_id") or "") == featured_id)
        if is_feat:
            draw.rectangle((x0 + 2, ry + 2, x1 - 2, ry + row_h - 2), fill=HIGHLIGHT_BG)
            draw.rectangle((x0 + 2, ry + 2, x0 + 10, ry + row_h - 2), fill=ACCENT)

        tip = str(g.get("tipoff_cet") or "").strip()
        bw = 176
        bh = 50
        bx0 = x0 + 30
        by0 = ry + (row_h - bh) // 2
        draw.rounded_rectangle(
            (bx0, by0, bx0 + bw, by0 + bh),
            radius=25,
            fill=ACCENT if is_feat else SOFT_BG,
            outline=ACCENT if is_feat else LINE,
            width=2,
        )
        t_fit = _fit_text(draw, tip, fonts["row_time"], bw - 20)
        bbox = draw.textbbox((0, 0), t_fit, font=fonts["row_time"])
        th = bbox[3] - bbox[1]
        _draw_centered_text(draw, bx0 + bw / 2, by0 + (bh - th) / 2 - bbox[1], t_fit, fonts["row_time"], PAPER if is_feat else INK)

        away = str(g.get("away") or "")
        home = str(g.get("home") or "")
        ar = str(g.get("away_record") or "")
        hr = str(g.get("home_record") or "")
        match_txt = f"{away} ({ar}) @ {home} ({hr})" if (ar and hr) else f"{away} @ {home}"

        arank, hrank = g.get("away_rank"), g.get("home_rank")
        meta_txt = f"#{arank} vs #{hrank}" if (arank is not None and hrank is not None) else ""
        meta_w = int(draw.textlength(meta_txt, font=fonts["row_meta"])) + 20 if meta_txt else 0

        tx = bx0 + bw + 26
        max_match_w = (x1 - 30 - meta_w) - tx
        m_fit = _fit_text(draw, match_txt, fonts["row_main"], max_match_w)
        mb = draw.textbbox((0, 0), m_fit, font=fonts["row_main"])
        draw.text((tx, ry + (row_h - (mb[3] - mb[1])) / 2 - mb[1]), m_fit, font=fonts["row_main"], fill=INK)

        if meta_txt:
            mtb = draw.textbbox((0, 0), meta_txt, font=fonts["row_meta"])
            mw = draw.textlength(meta_txt, font=fonts["row_meta"])
            draw.text((x1 - 30 - mw, ry + (row_h - (mtb[3] - mtb[1])) / 2 - mtb[1]), meta_txt, font=fonts["row_meta"], fill=MUTED)

        if r_i < len(chunk) - 1:
            draw.line((x0 + 30, ry + row_h, x1 - 30, ry + row_h), fill=LINE, width=2)
        ry += row_h

    canvas.save(out_path, format="PNG", optimize=True)


def _render_previa_duels(
    previa: dict, duels: list[dict], date_label: str, idx: int, total: int, fonts: dict, out_path: Path
) -> None:
    tz_label = str(previa.get("tz_label") or "CET")
    games_count = int(previa.get("games_count") or len(previa.get("games") or []))
    caption = f"Selección por match_score · {games_count} partidos en total"
    canvas, draw, margin_x, inner_w = _new_chrome(
        f"EL ACTA · LA PREVIA ({tz_label})", date_label, "Otros duelos clave", caption, idx, total, fonts
    )

    k = len(duels)
    gap = 30
    stage_y0, stage_y1 = 250, 1474
    card_h = min(370, ((stage_y1 - stage_y0) - gap * (k - 1)) // max(1, k))
    total_h = card_h * k + gap * (k - 1)
    cy = stage_y0 + ((stage_y1 - stage_y0) - total_h) // 2

    title_font = _find_font(SERIF_BOLD, 66)
    for g in duels:
        _draw_shadow_card(draw, margin_x, cy, CANVAS_W - margin_x, cy + card_h, accent_top=True)
        tip = str(g.get("tipoff_cet") or "").strip()
        if tip:
            bw = int(draw.textlength(tip, font=fonts["row_time"])) + 38
            draw.rounded_rectangle((margin_x + 40, cy + 34, margin_x + 40 + bw, cy + 80), radius=23, fill=INK)
            draw.text((margin_x + 59, cy + 44), tip, font=fonts["row_time"], fill=PAPER)

        arank, hrank = g.get("away_rank"), g.get("home_rank")
        if arank is not None and hrank is not None:
            rt = f"#{arank} vs #{hrank}"
            rw = draw.textlength(rt, font=fonts["row_meta"])
            draw.text((CANVAS_W - margin_x - 40 - rw, cy + 44), rt, font=fonts["row_meta"], fill=MUTED)

        away = str(g.get("away") or "")
        home = str(g.get("home") or "")
        aname = str(g.get("away_name") or "")
        hname = str(g.get("home_name") or "")
        draw.text((margin_x + 40, cy + 104), f"{away} @ {home}", font=title_font, fill=INK)
        if aname or hname:
            names = " vs ".join(x for x in (aname, hname) if x)
            draw.text((margin_x + 40, cy + 186), _fit_text(draw, names, fonts["team_name"], inner_w - 80), font=fonts["team_name"], fill=MUTED)

        draw.line((margin_x + 40, cy + 238, CANVAS_W - margin_x - 40, cy + 238), fill=LINE, width=2)

        def _team_summary(code: str, rec_k: str, diff_k: str, str_k: str) -> str:
            parts = []
            if g.get(rec_k):
                parts.append(str(g[rec_k]))
            d = _fmt_diff(g.get(diff_k))
            if d:
                parts.append(f"dif. {d}")
            if g.get(str_k):
                parts.append(str(g[str_k]))
            return f"{code}: " + ", ".join(parts) if parts else code

        line_txt = (
            _team_summary(away, "away_record", "away_diff", "away_streak")
            + "   ·   "
            + _team_summary(home, "home_record", "home_diff", "home_streak")
        )
        lines = _wrap_lines(draw, line_txt, fonts["body_bold"], inner_w - 80, max_lines=2)
        ly = cy + 260
        for ln in lines:
            draw.text((margin_x + 40, ly), ln, font=fonts["body_bold"], fill=INK)
            ly += 40

        cy += card_h + gap

    canvas.save(out_path, format="PNG", optimize=True)


# ---------- ENSAMBLADO FFMPEG ----------

def _encode_frames_to_mp4(
    frame_paths: list[Path],
    out_mp4: Path,
    slide_seconds: float,
    fade_seconds: float,
    transition: str,
    fps: int,
) -> Path:
    if not frame_paths:
        raise ValueError("No hay frames para codificar.")
    tmp_mp4 = out_mp4.with_name(f".{out_mp4.stem}.tmp.mp4")

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    for fp in frame_paths:
        cmd.extend(["-loop", "1", "-t", f"{slide_seconds:.2f}", "-framerate", str(fps), "-i", str(fp)])

    total = len(frame_paths)
    if total == 1:
        filters = [f"[0:v]scale={CANVAS_W}:{CANVAS_H},setsar=1,format=yuv420p,fps={fps},settb=AVTB[vout]"]
    else:
        filters = [
            f"[{i}:v]scale={CANVAS_W}:{CANVAS_H},setsar=1,format=yuv420p,fps={fps},settb=AVTB[v{i}]"
            for i in range(total)
        ]
        prev = "v0"
        step = slide_seconds - fade_seconds
        for k in range(1, total):
            offset = k * step
            out_label = "vout" if k == total - 1 else f"x{k}"
            filters.append(
                f"[{prev}][v{k}]xfade=transition={transition}:duration={fade_seconds:.2f}:offset={offset:.2f}[{out_label}]"
            )
            prev = out_label

    cmd.extend([
        "-filter_complex", ";".join(filters),
        "-map", "[vout]",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-r", str(fps),
        "-an",
        str(tmp_mp4),
    ])

    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        tmp_mp4.unlink(missing_ok=True)
        err = (proc.stderr or "").strip()[-800:]
        raise RuntimeError(f"FFmpeg falló (rc={proc.returncode}): {err}")

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    os.replace(tmp_mp4, out_mp4)
    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    print(f"OK vídeo generado: {out_mp4} ({size_mb:.2f} MB)")

    if shutil.which("ffprobe"):
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate:format=duration",
                "-of", "default=noprint_wrappers=1",
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0:
            print(probe.stdout.strip())
    return out_mp4


def build_lupa_reel_mp4(
    slate_date: str,
    slide_seconds: float = 3.6,
    fade_seconds: float = 0.4,
    transition: str = "smoothleft",
    fps: int = 30,
    keep_frames: bool = False,
) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("No se encontró 'ffmpeg' en PATH.")
    if fade_seconds <= 0 or fade_seconds >= slide_seconds / 2:
        raise ValueError("fade_seconds debe ser > 0 y menor que la mitad de slide_seconds.")

    slot_dir = CONTENT_DIR / "nba" / slate_date / "lupa"
    json_path = slot_dir / "lupa.json"
    if not json_path.exists():
        raise FileNotFoundError(f"No existe {json_path}")

    lupa = json.loads(json_path.read_text(encoding="utf-8"))
    card_path = slot_dir / "lupa_card.png"
    fonts = _load_fonts()
    date_label = str(lupa.get("date_es") or _format_date_es(slate_date))
    out_mp4 = slot_dir / "lupa_9x16.mp4"

    total = 3 if card_path.exists() else 2
    with tempfile.TemporaryDirectory(prefix="el_acta_lupa_") as td:
        tmp_dir = Path(td)
        frames: list[Path] = []

        f1 = tmp_dir / "frame_01.png"
        _render_lupa_hero(lupa, date_label, 1, total, fonts, f1)
        frames.append(f1)

        if card_path.exists():
            f2 = tmp_dir / "frame_02.png"
            _render_card_frame(
                "EL ACTA · LA LUPA",
                date_label,
                "Ficha visual",
                str(lupa.get("bar_label") or lupa.get("short_line") or ""),
                card_path,
                2,
                total,
                fonts,
                f2,
            )
            frames.append(f2)

        f3 = tmp_dir / f"frame_{total:02d}.png"
        _render_lupa_metrics(lupa, date_label, total, total, fonts, f3)
        frames.append(f3)

        if keep_frames:
            dbg_dir = slot_dir / "_reel_frames"
            dbg_dir.mkdir(parents=True, exist_ok=True)
            for fp in frames:
                shutil.copy2(fp, dbg_dir / fp.name)

        return _encode_frames_to_mp4(frames, out_mp4, slide_seconds, fade_seconds, transition, fps)


def build_previa_reel_mp4(
    preview_date: str,
    slide_seconds: float = 3.6,
    fade_seconds: float = 0.4,
    transition: str = "smoothleft",
    fps: int = 30,
    keep_frames: bool = False,
) -> Path | None:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("No se encontró 'ffmpeg' en PATH.")
    if fade_seconds <= 0 or fade_seconds >= slide_seconds / 2:
        raise ValueError("fade_seconds debe ser > 0 y menor que la mitad de slide_seconds.")

    slot_dir = CONTENT_DIR / "nba" / "_previews" / preview_date
    json_path = slot_dir / "previa.json"
    if not json_path.exists():
        raise FileNotFoundError(f"No existe {json_path}")

    previa = json.loads(json_path.read_text(encoding="utf-8"))
    games = [g for g in (previa.get("games") or []) if isinstance(g, dict)]
    games_count = int(previa.get("games_count", len(games)))
    if games_count == 0 or not games:
        print(f"[OMITIDO] Sin partidos en previa {preview_date}; no se genera vídeo.")
        return None

    featured = previa.get("featured") if isinstance(previa.get("featured"), dict) else games[0]
    featured_id = str(featured.get("game_id") or "")
    card_path = slot_dir / "previa_card.png"
    fonts = _load_fonts()
    tz_label = str(previa.get("tz_label") or "CET")
    display_date = str(previa.get("display_date_es") or _format_date_es(preview_date))
    date_label = f"Madrugada {display_date}"
    out_mp4 = slot_dir / "previa_9x16.mp4"

    chunks = [games[i : i + 10] for i in range(0, len(games), 10)]
    others = [g for g in games if str(g.get("game_id") or "") != featured_id]
    others.sort(key=lambda g: float(g.get("match_score") or 0.0), reverse=True)
    duels = others[:3]
    has_tail_duels = len(duels) >= 2
    has_tail_card = (not has_tail_duels) and card_path.exists()

    total = 1 + len(chunks) + (1 if (has_tail_duels or has_tail_card) else 0)
    with tempfile.TemporaryDirectory(prefix="el_acta_previa_") as td:
        tmp_dir = Path(td)
        frames: list[Path] = []
        idx = 1

        f_feat = tmp_dir / f"frame_{idx:02d}.png"
        _render_previa_featured(previa, featured, date_label, idx, total, fonts, f_feat)
        frames.append(f_feat)
        idx += 1

        for c_i, chunk in enumerate(chunks, 1):
            ag_title = f"Agenda {tz_label}" if len(chunks) == 1 else f"Agenda {tz_label} ({c_i}/{len(chunks)})"
            f_ag = tmp_dir / f"frame_{idx:02d}.png"
            _render_previa_agenda(previa, chunk, featured_id, ag_title, date_label, idx, total, fonts, f_ag)
            frames.append(f_ag)
            idx += 1

        if has_tail_duels:
            f_duels = tmp_dir / f"frame_{idx:02d}.png"
            _render_previa_duels(previa, duels, date_label, idx, total, fonts, f_duels)
            frames.append(f_duels)
        elif has_tail_card:
            f_card = tmp_dir / f"frame_{idx:02d}.png"
            _render_card_frame(
                f"EL ACTA · LA PREVIA ({tz_label})",
                date_label,
                "Cartelera de la noche",
                f"{games_count} partidos · Horarios en {tz_label}",
                card_path,
                idx,
                total,
                fonts,
                f_card,
            )
            frames.append(f_card)

        if keep_frames:
            dbg_dir = slot_dir / "_reel_frames"
            dbg_dir.mkdir(parents=True, exist_ok=True)
            for fp in frames:
                shutil.copy2(fp, dbg_dir / fp.name)

        return _encode_frames_to_mp4(frames, out_mp4, slide_seconds, fade_seconds, transition, fps)




def _bal_font(size: int, bold: bool = False, serif: bool = False):
    from core.renderer.carousel_4x5 import _font as _cf
    return _cf(size, bold=bold, serif=serif)


def _bal_wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int) -> list[str]:
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if len(lines) >= max_lines - 1:
                break
    lines.append(_fit_text(draw, cur, font, max_w))
    return lines[:max_lines]


def _bal_signed(val) -> str:
    try:
        n = float(val)
    except Exception:
        return "0"
    if n > 0:
        return f"+{int(n)}" if n.is_integer() else f"+{n:.1f}".replace(".", ",")
    if n < 0:
        return f"−{int(abs(n))}" if n.is_integer() else f"−{abs(n):.1f}".replace(".", ",")
    return "0"


def _bal_paste_portrait(
    canvas: Image.Image,
    draw: ImageDraw.ImageDraw,
    person_id: int,
    box: tuple[int, int, int, int],
    team: str = "",
    name: str = "",
) -> bool:
    from core.renderer.carousel_4x5 import _is_cutout_rgba, _load_portrait_safe
    portrait = _load_portrait_safe(person_id, team=team, name=name)
    if portrait is None:
        return False
    x0, y0, x1, y1 = box
    tw, th = x1 - x0, y1 - y0
    pw, ph = portrait.size
    if pw <= 0 or ph <= 0:
        return False
    resample = getattr(Image, "Resampling", Image).LANCZOS
    if _is_cutout_rgba(portrait):
        card = Image.new("RGBA", (tw, th), (239, 233, 220, 255))
        scale = min((tw * 0.94) / pw, (th * 0.94) / ph)
        nw, nh = max(1, int(pw * scale)), max(1, int(ph * scale))
        resized = portrait.resize((nw, nh), resample)
        card.paste(resized, ((tw - nw) // 2, th - nh), resized)
        crop = card.convert("RGB")
    else:
        scale = max(tw / pw, th / ph)
        nw, nh = max(tw, int(pw * scale)), max(th, int(ph * scale))
        resized = portrait.resize((nw, nh), resample)
        ox = (nw - tw) // 2
        oy = min(max(0, int((nh - th) * 0.15)), max(0, nh - th))
        crop = resized.crop((ox, oy, ox + tw, oy + th)).convert("RGB")
    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw, th), radius=26, fill=255)
    canvas.paste(crop, (x0, y0), mask)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=26, outline=LINE, width=2)
    return True

def build_balance_reel_mp4(
    week_end: str,
    slide_seconds: float = 3.8,
    fade_seconds: float = 0.4,
    transition: str = "smoothleft",
    fps: int = 30,
    keep_frames: bool = False,
) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("No se encontró 'ffmpeg' en PATH.")
    if fade_seconds <= 0 or fade_seconds >= slide_seconds / 2:
        raise ValueError("fade_seconds debe ser > 0 y menor que la mitad de slide_seconds.")

    slot_dir = CONTENT_DIR / "nba" / "_weekly" / week_end
    json_path = slot_dir / "balance.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"No existe {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    fonts = _load_fonts()
    date_label = str(data.get("display_range_es") or _format_date_es(week_end))
    out_mp4 = slot_dir / "balance_9x16.mp4"
    total = 5

    with tempfile.TemporaryDirectory(prefix="el_acta_balance_") as td:
        tmp = Path(td)
        frames: list[Path] = []

        # Frame 1: Portada
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · BALANCE SEMANAL", date_label, "Balance semanal",
            f"{data.get('window_label', '')} · {data.get('games_count', 0)} partidos analizados",
            1, total, fonts,
        )
        _draw_shadow_card(draw, mx, 250, mx + iw, 1480)
        draw.rectangle((mx, 250, mx + iw, 262), fill=ACCENT)
        _draw_pill(draw, CANVAS_W / 2, 310, str(data.get("window_label") or "").upper(), fonts["pill"], fill=HIGHLIGHT_BG, outline=ACCENT, text_fill=ACCENT)
        _draw_centered_text(draw, CANVAS_W / 2, 410, str(data.get("games_count", 0)), _bal_font(170, bold=True, serif=True), ACCENT)
        _draw_centered_text(draw, CANVAS_W / 2, 598, "PARTIDOS DISPUTADOS", fonts["stat_lbl"], MUTED)

        avg_str = f"{float(data.get('avg_total_pts', 0.0)):.1f}".replace(".", ",")
        gap = 24
        bw = (iw - 84 - gap) // 2
        for i, (lbl, val) in enumerate((("MEDIA PTS TOTALES", avg_str), ("FINALES ≤ 5 PTS", str(data.get("close_games", 0))))):
            bx0 = mx + 42 + i * (bw + gap)
            draw.rounded_rectangle((bx0, 690, bx0 + bw, 895), radius=20, fill=SOFT_BG, outline=LINE, width=2)
            _draw_centered_text(draw, bx0 + bw / 2, 728, val, _bal_font(76, bold=True, serif=True), INK)
            _draw_centered_text(draw, bx0 + bw / 2, 834, lbl, fonts["small_bold"], MUTED)

        cg = data.get("closest_game") or {}
        bg = data.get("biggest_margin_game") or {}
        yy = 945
        if cg:
            draw.rounded_rectangle((mx + 42, yy, mx + iw - 42, yy + 128), radius=18, fill=HIGHLIGHT_BG, outline=LINE, width=2)
            _draw_centered_text(draw, CANVAS_W / 2, yy + 22, "PARTIDO MÁS AJUSTADO", fonts["small_bold"], ACCENT)
            _draw_centered_text(draw, CANVAS_W / 2, yy + 60, f"{cg['away']} {cg['away_score']}–{cg['home_score']} {cg['home']} (margen {cg['margin']})", _bal_font(38, bold=True), INK)
            yy += 154
        if bg:
            draw.rounded_rectangle((mx + 42, yy, mx + iw - 42, yy + 128), radius=18, fill=SOFT_BG, outline=LINE, width=2)
            _draw_centered_text(draw, CANVAS_W / 2, yy + 22, "MAYOR DIFERENCIA", fonts["small_bold"], MUTED)
            _draw_centered_text(draw, CANVAS_W / 2, yy + 60, f"{bg['away']} {bg['away_score']}–{bg['home_score']} {bg['home']} (+{bg['margin']} pts)", _bal_font(38, bold=True), INK)
            yy += 166
        note_lines = _bal_wrap(draw, str(data.get("note") or ""), fonts["body"], iw - 84, 4)
        for ln in note_lines:
            _draw_centered_text(draw, CANVAS_W / 2, yy, ln, _bal_font(28), MUTED)
            yy += 42
        f1 = tmp / "frame_01.png"
        canvas.save(f1)
        frames.append(f1)

        # Frame 2: Pico de la semana
        hero = data.get("hero_performance") or {}
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · PICO SEMANAL", date_label, "Pico individual",
            f"{hero.get('name', '')} · {hero.get('team', '')} vs {hero.get('opp', '')}",
            2, total, fonts,
        )
        _draw_shadow_card(draw, mx, 250, mx + iw, 1480)
        draw.rectangle((mx, 250, mx + iw, 262), fill=ACCENT)
        _draw_pill(draw, CANVAS_W / 2, 304, "MEJOR LÍNEA DE LA SEMANA", fonts["pill"], fill=HIGHLIGHT_BG, outline=ACCENT, text_fill=ACCENT)

        has_pic = _bal_paste_portrait(
            canvas,
            draw,
            int(hero.get("person_id") or 0),
            (int(CANVAS_W / 2 - 165), 386, int(CANVAS_W / 2 + 165), 760),
            team=str(hero.get("team") or ""),
            name=str(hero.get("name") or ""),
        )
        ny = 795 if has_pic else 470
        _draw_centered_text(draw, CANVAS_W / 2, ny, _fit_text(draw, str(hero.get("name") or "—"), _bal_font(60, bold=True, serif=True), iw - 80), _bal_font(60, bold=True, serif=True), INK)
        _draw_centered_text(draw, CANVAS_W / 2, ny + 78, f"{hero.get('team', '')} vs {hero.get('opp', '')}  ·  {hero.get('slate_date', '')}", fonts["hero_sub"], MUTED)

        stat_y = ny + 168
        sw = (iw - 84 - 36) // 3
        for i, (lbl, val, col) in enumerate((("PTS", str(hero.get("pts", 0)), ACCENT), ("REB", str(hero.get("reb", 0)), INK), ("AST", str(hero.get("ast", 0)), INK))):
            sx0 = mx + 42 + i * (sw + 18)
            draw.rounded_rectangle((sx0, stat_y, sx0 + sw, stat_y + 210), radius=20, fill=SOFT_BG, outline=LINE, width=2)
            _draw_centered_text(draw, sx0 + sw / 2, stat_y + 34, val, _bal_font(92, bold=True, serif=True), col)
            _draw_centered_text(draw, sx0 + sw / 2, stat_y + 150, lbl, fonts["stat_lbl"], MUTED)

        chip = f"TC {hero.get('fg') or '—'}   ·   3PT {hero.get('tp') or '—'}   ·   ±{_bal_signed(hero.get('plus_minus', 0))}"
        _draw_pill(draw, CANVAS_W / 2, stat_y + 248, chip, fonts["pill"], fill=HIGHLIGHT_BG, outline=LINE, text_fill=INK, height=58)
        hy = stat_y + 338
        for ln in _bal_wrap(draw, str(data.get("headline") or ""), _bal_font(31, bold=True, serif=True), iw - 92, 3):
            _draw_centered_text(draw, CANVAS_W / 2, hy, ln, _bal_font(31, bold=True, serif=True), INK)
            hy += 44
        f2 = tmp / "frame_02.png"
        canvas.save(f2)
        frames.append(f2)

        # Frame 3: Top 5 actuaciones
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · TOP 5 ACTUACIONES", date_label, "Top 5 actuaciones",
            "Puntos / Rebotes / Asistencias en la ventana",
            3, total, fonts,
        )
        ry = 266
        for rank, rec in enumerate(data.get("top_single_games") or [], 1):
            _draw_shadow_card(draw, mx, ry, mx + iw, ry + 214)
            if rank == 1:
                draw.rectangle((mx, ry, mx + 12, ry + 214), fill=ACCENT)
            draw.text((mx + 38, ry + 72), f"#{rank}", font=_bal_font(48, bold=True, serif=True), fill=ACCENT if rank == 1 else MUTED)
            draw.text((mx + 132, ry + 42), _fit_text(draw, str(rec.get("name") or ""), _bal_font(38, bold=True), 490), font=_bal_font(38, bold=True), fill=INK)
            draw.text((mx + 132, ry + 104), f"{rec.get('team', '')} vs {rec.get('opp', '')}  ·  {rec.get('slate_date', '')}", font=fonts["row_meta"], fill=MUTED)
            draw.text((mx + 132, ry + 144), f"TC {rec.get('fg') or '—'}  ·  ±{_bal_signed(rec.get('plus_minus', 0))}  ·  {'Victoria' if rec.get('won') else 'Derrota'}", font=fonts["small_bold"], fill=ACCENT if rec.get("won") else MUTED)
            stat_r = f"{rec.get('pts', 0)}/{rec.get('reb', 0)}/{rec.get('ast', 0)}"
            sr_w = draw.textlength(stat_r, font=_bal_font(46, bold=True, serif=True))
            draw.text((mx + iw - 36 - sr_w, ry + 70), stat_r, font=_bal_font(46, bold=True, serif=True), fill=INK)
            ry += 242
        f3 = tmp / "frame_03.png"
        canvas.save(f3)
        frames.append(f3)

        # Frame 4: Equipos + constancia
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · EQUIPOS Y PULSO", date_label, "Equipos de la semana",
            "Balance en la ventana y presencias en el Top 15 diario",
            4, total, fonts,
        )
        draw.text((mx, 250), "MEJORES EQUIPOS (VENTANA)", font=fonts["kicker"], fill=ACCENT)
        _draw_shadow_card(draw, mx, 294, mx + iw, 826)
        ty = 324
        for i, t in enumerate(data.get("top_teams") or [], 1):
            if i > 1:
                draw.line((mx + 34, ty - 12, mx + iw - 34, ty - 12), fill=LINE, width=2)
            draw.text((mx + 38, ty + 14), f"{i}.  {t['tricode']} · {t['name']}", font=_bal_font(34, bold=True), fill=INK)
            rs = f"{t['record']}  ({_bal_signed(t['diff'])})"
            rw = draw.textlength(rs, font=_bal_font(34, bold=True))
            draw.text((mx + iw - 38 - rw, ty + 14), rs, font=_bal_font(34, bold=True), fill=ACCENT if t["diff"] > 0 else INK)
            ty += 98

        draw.text((mx, 876), "MÁS PRESENCIAS EN EL TOP 15 DIARIO", font=fonts["kicker"], fill=INK)
        _draw_shadow_card(draw, mx, 920, mx + iw, 1460)
        fy = 950
        for i, a in enumerate(data.get("top_frequent") or [], 1):
            if i > 1:
                draw.line((mx + 34, fy - 12, mx + iw - 34, fy - 12), fill=LINE, width=2)
            draw.text((mx + 38, fy + 16), _fit_text(draw, f"{a['name']} ({a['team']})", _bal_font(32, bold=True), 590), font=_bal_font(32, bold=True), fill=INK)
            badge = f"{a['top15_count']}×" + (f" · {a['mvp_count']} MVP" if a.get("mvp_count") else "")
            bw2 = draw.textlength(badge, font=_bal_font(30, bold=True))
            draw.text((mx + iw - 38 - bw2, fy + 16), badge, font=_bal_font(30, bold=True), fill=ACCENT if a.get("mvp_count") else MUTED)
            fy += 98
        f4 = tmp / "frame_04.png"
        canvas.save(f4)
        frames.append(f4)

        # Frame 5: Clasificación Este / Oeste + movimientos
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · CLASIFICACIÓN", date_label, "Clasificación NBA",
            f"Cierre al {data.get('standings_snapshot_date', week_end)} · Balance completo en la web",
            5, total, fonts,
        )
        for idx_c, (title_c, rows, y0) in enumerate((
            ("CONFERENCIA ESTE · TOP 5", data.get("east_top5") or [], 266),
            ("CONFERENCIA OESTE · TOP 5", data.get("west_top5") or [], 752),
        )):
            _draw_shadow_card(draw, mx, y0, mx + iw, y0 + 448)
            draw.rectangle((mx, y0, mx + iw, y0 + 10), fill=ACCENT if idx_c == 0 else INK)
            draw.text((mx + 34, y0 + 28), title_c, font=fonts["kicker"], fill=ACCENT if idx_c == 0 else INK)
            ry2 = y0 + 82
            for r in rows:
                draw.line((mx + 32, ry2 - 8, mx + iw - 32, ry2 - 8), fill=LINE, width=1)
                draw.text((mx + 36, ry2 + 8), f"{r['rank']}.  {r['tricode']}  ·  {r['name']}", font=_bal_font(30, bold=True), fill=INK)
                rs = f"{r['w']}-{r['l']}   {r['streak']}"
                rw = draw.textlength(rs, font=_bal_font(28, bold=True))
                draw.text((mx + iw - 36 - rw, ry2 + 10), rs, font=_bal_font(28, bold=True), fill=MUTED)
                ry2 += 70

        _draw_shadow_card(draw, mx, 1238, mx + iw, 1480)
        draw.text((mx + 34, 1262), "MOVIMIENTOS DE PUESTO", font=fonts["kicker"], fill=ACCENT)
        up = data.get("movers_up") or []
        down = data.get("movers_down") or []
        if up or down:
            line_up = "Suben: " + (", ".join(f"{m['tricode']} {m['from_rank']}º→{m['to_rank']}º" for m in up[:3]) or "—")
            line_dn = "Bajan: " + (", ".join(f"{m['tricode']} {m['from_rank']}º→{m['to_rank']}º" for m in down[:3]) or "—")
            draw.text((mx + 34, 1318), _fit_text(draw, line_up, _bal_font(32, bold=True), iw - 68), font=_bal_font(32, bold=True), fill=INK)
            draw.text((mx + 34, 1384), _fit_text(draw, line_dn, _bal_font(32, bold=True), iw - 68), font=_bal_font(32, bold=True), fill=MUTED)
        else:
            draw.text((mx + 34, 1338), "Sin comparativa (se necesitan ≥ 2 jornadas en la ventana).", font=_bal_font(28), fill=MUTED)
        f5 = tmp / "frame_05.png"
        canvas.save(f5)
        frames.append(f5)

        if keep_frames:
            dbg_dir = slot_dir / "_reel_frames"
            dbg_dir.mkdir(parents=True, exist_ok=True)
            for fp in frames:
                shutil.copy2(fp, dbg_dir / fp.name)

        return _encode_frames_to_mp4(frames, out_mp4, slide_seconds, fade_seconds, transition, fps)




def _mapa_fmt_es(val, decimals: int = 1, signed: bool = False) -> str:
    try:
        n = float(val)
    except Exception:
        return "0"
    s = f"{abs(n):.{decimals}f}".replace(".", ",")
    if n < 0 and float(f"{abs(n):.{decimals}f}") > 0:
        return f"−{s}"
    if signed and n > 0 and float(f"{abs(n):.{decimals}f}") > 0:
        return f"+{s}"
    return s


def build_mapa_reel_mp4(
    target_date: str,
    slide_seconds: float = 3.8,
    fade_seconds: float = 0.4,
    transition: str = "smoothleft",
    fps: int = 30,
    keep_frames: bool = False,
) -> Path:
    from core.renderer.carousel_4x5 import MAPA_QUAD_COLORS, MAPA_QUAD_TINTS, draw_mapa_scatter

    if not shutil.which("ffmpeg"):
        raise RuntimeError("No se encontró 'ffmpeg' en PATH.")
    if fade_seconds <= 0 or fade_seconds >= slide_seconds / 2:
        raise ValueError("fade_seconds debe ser > 0 y menor que la mitad de slide_seconds.")

    slot_dir = CONTENT_DIR / "nba" / "_mapa" / target_date
    json_path = slot_dir / "mapa.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"No existe {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    fonts = _load_fonts()
    date_label = str(data.get("display_date_es") or _format_date_es(target_date))
    out_mp4 = slot_dir / "mapa_9x16.mp4"
    total = 5

    with tempfile.TemporaryDirectory(prefix="el_acta_mapa_") as td:
        tmp = Path(td)
        frames: list[Path] = []

        # Frame 1: Portada
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · EL MAPA NBA", date_label, "El Mapa NBA",
            f"30 equipos · media {_mapa_fmt_es(data.get('avg_ppg', 115), 1)} pts/PJ",
            1, total, fonts,
        )
        _draw_shadow_card(draw, mx, 250, mx + iw, 1480)
        draw.rectangle((mx, 250, mx + iw, 262), fill=ACCENT)
        _draw_pill(draw, CANVAS_W / 2, 306, f"30 EQUIPOS · {data.get('min_gp', 0)}–{data.get('max_gp', 0)} PJ", fonts["pill"], fill=HIGHLIGHT_BG, outline=ACCENT, text_fill=ACCENT)

        qc = data.get("quadrant_counts") or {}
        qex = data.get("quadrant_examples") or {}
        quads = [
            ("cerrojo", "CERROJO", "Menos ataque · más defensa"),
            ("elite", "ÉLITE", "Más ataque · más defensa"),
            ("obras", "EN OBRAS", "Bajo la media en ambos"),
            ("polvora", "PÓLVORA", "Más ataque · peor defensa"),
        ]
        gap = 24
        qw = (iw - 76 - gap) // 2
        for iq, (qk, qt, qd) in enumerate(quads):
            col, row = iq % 2, iq // 2
            qx0 = mx + 38 + col * (qw + gap)
            qy0 = 408 + row * 282
            draw.rounded_rectangle((qx0, qy0, qx0 + qw, qy0 + 252), radius=22, fill=MAPA_QUAD_TINTS[qk], outline=LINE, width=2)
            draw.rounded_rectangle((qx0, qy0, qx0 + 12, qy0 + 252), radius=4, fill=MAPA_QUAD_COLORS[qk])
            draw.text((qx0 + 30, qy0 + 24), qt, font=_bal_font(25, bold=True), fill=MAPA_QUAD_COLORS[qk])
            _draw_centered_text(draw, qx0 + qw / 2 + 6, qy0 + 68, str(qc.get(qk, 0)), _bal_font(96, bold=True, serif=True), INK)
            _draw_centered_text(draw, qx0 + qw / 2 + 6, qy0 + 178, _fit_text(draw, qd, _bal_font(20), qw - 40), _bal_font(20), MUTED)
            _draw_centered_text(draw, qx0 + qw / 2 + 6, qy0 + 208, _fit_text(draw, " · ".join(qex.get(qk) or []), _bal_font(22, bold=True), qw - 40), _bal_font(22, bold=True), INK)

        draw.rounded_rectangle((mx + 38, 1002, mx + iw - 38, 1096), radius=18, fill=SOFT_BG, outline=LINE, width=2)
        _draw_centered_text(draw, CANVAS_W / 2, 1030, f"MEDIA LIGA: {_mapa_fmt_es(data.get('avg_ppg', 115), 1)} PTS / PJ", _bal_font(29, bold=True), INK)

        ny = 1140
        for ln in _bal_wrap(draw, str(data.get("note") or ""), _bal_font(29), iw - 84, 5):
            _draw_centered_text(draw, CANVAS_W / 2, ny, ln, _bal_font(29), MUTED)
            ny += 44
        f1 = tmp / "frame_01.png"
        canvas.save(f1)
        frames.append(f1)

        # Frame 2: Gráfico de dispersión 30 equipos
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · ATAQUE VS. DEFENSA", date_label, "Ataque vs. Defensa",
            "Arriba derecha: Élite · Abajo izquierda: En obras",
            2, total, fonts,
        )
        _draw_shadow_card(draw, mx, 260, mx + iw, 1465)
        draw_mapa_scatter(draw, data, (mx + 12, 286, mx + iw - 12, 1435))
        f2 = tmp / "frame_02.png"
        canvas.save(f2)
        frames.append(f2)

        # Frame 3: Margen real vs esperado
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · MARGEN VS. VICTORIAS", date_label, "Real vs. esperado",
            "Victorias reales frente a lo que indica su diferencial de puntos",
            3, total, fonts,
        )
        for ci, (lbl, items, col, tint) in enumerate((
            ("POR ENCIMA DE SU MARGEN", data.get("overperformers") or [], "#2F5D4B", "#EAEFE9"),
            ("POR DEBAJO DE SU MARGEN", data.get("underperformers") or [], ACCENT, "#F4EAE3"),
        )):
            y0 = 266 + ci * 612
            _draw_shadow_card(draw, mx, y0, mx + iw, y0 + 572)
            draw.rectangle((mx, y0, mx + iw, y0 + 12), fill=col)
            draw.text((mx + 34, y0 + 30), lbl, font=fonts["kicker"], fill=col)
            draw.text((mx + iw - 350, y0 + 32), "REAL   ESP.   DIF.", font=_bal_font(20, bold=True), fill=MUTED)
            ry = y0 + 82
            for t in items[:4]:
                draw.line((mx + 32, ry, mx + iw - 32, ry), fill=LINE, width=1)
                draw.text((mx + 36, ry + 26), f"{t['tricode']} · {t['name']}", font=_bal_font(34, bold=True), fill=INK)
                draw.text((mx + 36, ry + 72), f"{t['conf']}  ·  dif. {_mapa_fmt_es(t['diff'], 1, signed=True)}", font=fonts["row_meta"], fill=MUTED)
                draw.text((mx + iw - 355, ry + 34), str(t["record"]), font=_bal_font(32, bold=True), fill=INK)
                draw.text((mx + iw - 245, ry + 34), _mapa_fmt_es(t["exp_w"], 1), font=_bal_font(32), fill=MUTED)
                _draw_pill(draw, mx + iw - 92, ry + 26, _mapa_fmt_es(t["luck"], 1, signed=True), _bal_font(25, bold=True), fill=tint, outline=col, text_fill=col, pad_x=18, height=50)
                ry += 118
        f3 = tmp / "frame_03.png"
        canvas.save(f3)
        frames.append(f3)

        # Frame 4: Termómetro L10 y rachas
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · TERMÓMETRO NBA", date_label, "Rachas y forma",
            "Balance en los últimos 10 partidos y racha actual",
            4, total, fonts,
        )
        for ci, (lbl, items, col, tint) in enumerate((
            ("MÁS CALIENTES", data.get("hot_teams") or [], "#2F5D4B", "#EAEFE9"),
            ("MÁS FRÍOS", data.get("cold_teams") or [], ACCENT, "#F4EAE3"),
        )):
            y0 = 266 + ci * 612
            _draw_shadow_card(draw, mx, y0, mx + iw, y0 + 572)
            draw.rectangle((mx, y0, mx + iw, y0 + 12), fill=col)
            draw.text((mx + 34, y0 + 30), lbl, font=fonts["kicker"], fill=col)
            ry = y0 + 82
            for idx_t, t in enumerate(items[:5], 1):
                draw.line((mx + 32, ry, mx + iw - 32, ry), fill=LINE, width=1)
                draw.text((mx + 36, ry + 28), f"{idx_t}.", font=_bal_font(30, bold=True, serif=True), fill=col if idx_t == 1 else MUTED)
                draw.text((mx + 92, ry + 24), _fit_text(draw, f"{t['tricode']} · {t['name']} ({t['record']})", _bal_font(32, bold=True), 490), font=_bal_font(32, bold=True), fill=INK)
                draw.text((mx + iw - 270, ry + 26), str(t["l10"]), font=_bal_font(32, bold=True), fill=INK)
                _draw_pill(draw, mx + iw - 92, ry + 18, str(t["streak_es"]), _bal_font(24, bold=True), fill=tint, outline=col, text_fill=col, pad_x=18, height=48)
                ry += 94
        f4 = tmp / "frame_04.png"
        canvas.save(f4)
        frames.append(f4)

        # Frame 5: Este vs Oeste + top 3 ataques/defensas
        canvas, draw, mx, iw = _new_chrome(
            "EL ACTA · ESTE VS. OESTE", date_label, "Este vs. Oeste",
            "Balance completo con los 30 equipos en la web",
            5, total, fonts,
        )
        confs = data.get("conferences") or {}
        cw = (iw - 24) // 2
        for ci, (cname, col) in enumerate((("Este", ACCENT), ("Oeste", "#2F5D4B"))):
            cd = confs.get(cname) or {}
            cx0 = mx + ci * (cw + 24)
            _draw_shadow_card(draw, cx0, 266, cx0 + cw, 742)
            draw.rectangle((cx0, 266, cx0 + cw, 278), fill=col)
            _draw_centered_text(draw, cx0 + cw / 2, 306, cname.upper(), _bal_font(30, bold=True), col)
            _draw_centered_text(draw, cx0 + cw / 2, 366, _mapa_fmt_es(cd.get("diff_pg", 0), 1, signed=True), _bal_font(96, bold=True, serif=True), INK)
            _draw_centered_text(draw, cx0 + cw / 2, 488, "dif. medio pts/PJ", _bal_font(23), MUTED)
            draw.line((cx0 + 30, 536, cx0 + cw - 30, 536), fill=LINE, width=2)
            _draw_centered_text(draw, cx0 + cw / 2, 560, f"ATQ {_mapa_fmt_es(cd.get('pf_pg', 0), 1)} · DEF {_mapa_fmt_es(cd.get('pa_pg', 0), 1)}", _bal_font(24, bold=True), INK)
            cq = cd.get("quadrants") or {}
            _draw_centered_text(draw, cx0 + cw / 2, 616, f"Élite {cq.get('elite', 0)} · Pólv. {cq.get('polvora', 0)}", _bal_font(22), MUTED)
            _draw_centered_text(draw, cx0 + cw / 2, 658, f"Cerrojo {cq.get('cerrojo', 0)} · Obras {cq.get('obras', 0)}", _bal_font(22), MUTED)

        for ci, (hdr, items, mk, col) in enumerate((
            ("TOP 3 ATAQUES (PTS / PJ)", data.get("top_offense") or [], "pf_pg", ACCENT),
            ("TOP 3 DEFENSAS (ENCAJADOS / PJ)", data.get("top_defense") or [], "pa_pg", "#2F5D4B"),
        )):
            y0 = 786 + ci * 356
            _draw_shadow_card(draw, mx, y0, mx + iw, y0 + 322)
            draw.text((mx + 34, y0 + 26), hdr, font=fonts["kicker"], fill=col)
            ry = y0 + 78
            for rk, t in enumerate(items[:3], 1):
                draw.line((mx + 32, ry, mx + iw - 32, ry), fill=LINE, width=1)
                draw.text((mx + 36, ry + 18), f"{rk}.  {t['tricode']} · {t['name']}", font=_bal_font(34, bold=True), fill=INK)
                vs = _mapa_fmt_es(t.get(mk, 0), 1)
                vw = draw.textlength(vs, font=_bal_font(38, bold=True, serif=True))
                draw.text((mx + iw - 36 - vw, ry + 16), vs, font=_bal_font(38, bold=True, serif=True), fill=col)
                ry += 74
        f5 = tmp / "frame_05.png"
        canvas.save(f5)
        frames.append(f5)

        if keep_frames:
            dbg_dir = slot_dir / "_reel_frames"
            dbg_dir.mkdir(parents=True, exist_ok=True)
            for fp in frames:
                shutil.copy2(fp, dbg_dir / fp.name)

        return _encode_frames_to_mp4(frames, out_mp4, slide_seconds, fade_seconds, transition, fps)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generar vídeo vertical 9:16 propio para La lupa o La previa.")
    parser.add_argument("--slot", choices=["lupa", "previa", "balance", "mapa"], required=True)
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD (jornada en lupa, fecha previa en previa)")
    parser.add_argument("--slide-seconds", type=float, default=3.6)
    parser.add_argument("--fade-seconds", type=float, default=0.4)
    parser.add_argument("--transition", default="smoothleft")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    if args.slot == "lupa":
        build_lupa_reel_mp4(
            slate_date=args.date,
            slide_seconds=args.slide_seconds,
            fade_seconds=args.fade_seconds,
            transition=args.transition,
            fps=args.fps,
            keep_frames=args.keep_frames,
        )
    elif args.slot == "balance":
        build_balance_reel_mp4(
            week_end=args.date,
            slide_seconds=args.slide_seconds,
            fade_seconds=args.fade_seconds,
            transition=args.transition,
            fps=args.fps,
            keep_frames=args.keep_frames,
        )
    elif args.slot == "mapa":
        build_mapa_reel_mp4(
            target_date=args.date,
            slide_seconds=args.slide_seconds,
            fade_seconds=args.fade_seconds,
            transition=args.transition,
            fps=args.fps,
            keep_frames=args.keep_frames,
        )
    else:
        build_previa_reel_mp4(
            preview_date=args.date,
            slide_seconds=args.slide_seconds,
            fade_seconds=args.fade_seconds,
            transition=args.transition,
            fps=args.fps,
            keep_frames=args.keep_frames,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
