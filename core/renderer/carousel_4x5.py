from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from core.config import CONTENT_DIR, PALETTE

W = 1080
H = 1350
MARGIN = 64

PAPER = PALETTE.get("paper", "#F6F2E9")
CARD_BG = PALETTE.get("card", "#FBF8F2")
INK = PALETTE.get("ink", "#181615")
MUTED = PALETTE.get("muted", "#6B655D")
ACCENT = PALETTE.get("accent", "#B33A22")
LINE = PALETTE.get("line", "#D8D0C2")
SHADOW = "#E5DDD0"
SOFT_BG = "#EFE9DD"
HIGHLIGHT_BG = "#F3EAE2"

RESAMPLE_LANCZOS = getattr(Image, "Resampling", Image).LANCZOS


@lru_cache(maxsize=64)
def _resolve_font_path(bold: bool = False, serif: bool = False) -> str | None:
    if serif:
        fc_patterns = (
            ["Liberation Serif:style=Bold", "DejaVu Serif:style=Bold", "Noto Serif:style=Bold"]
            if bold
            else ["Liberation Serif:style=Regular", "DejaVu Serif:style=Regular", "Noto Serif:style=Regular"]
        )
        fallbacks = (
            [
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
            ]
        )
    else:
        fc_patterns = (
            ["Liberation Sans:style=Bold", "DejaVu Sans:style=Bold", "Noto Sans:style=Bold"]
            if bold
            else ["Liberation Sans:style=Regular", "DejaVu Sans:style=Regular", "Noto Sans:style=Regular"]
        )
        fallbacks = (
            [
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
            ]
            if bold
            else [
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
            ]
        )

    for fp in fallbacks:
        if Path(fp).is_file():
            return fp

    if shutil.which("fc-match"):
        for pat in fc_patterns:
            try:
                out = subprocess.check_output(
                    ["fc-match", "-f", "%{file}", pat],
                    text=True,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                ).strip()
                if out and Path(out).is_file():
                    return out
            except Exception:
                continue
    return None


@lru_cache(maxsize=128)
def _font(size: int, bold: bool = False, serif: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    fp = _resolve_font_path(bold=bold, serif=serif)
    if fp:
        try:
            return ImageFont.truetype(fp, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _text_w(draw: ImageDraw.ImageDraw, text: str, font: Any) -> int:
    if not text:
        return 0
    box = draw.textbbox((0, 0), text, font=font)
    return int(box[2] - box[0])


def _fit_line(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> str:
    clean = " ".join(str(text or "").split())
    if _text_w(draw, clean, font) <= max_w:
        return clean
    out = clean
    while len(out) > 1 and _text_w(draw, out + "…", font) > max_w:
        out = out[:-1]
    return out.rstrip(" ,.;:-") + "…"


def _shrink_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    start_size: int,
    min_size: int,
    max_w: int,
    bold: bool = True,
    serif: bool = False,
) -> Any:
    size = start_size
    while size > min_size:
        f = _font(size, bold=bold, serif=serif)
        if _text_w(draw, text, f) <= max_w:
            return f
        size -= 2
    return _font(min_size, bold=bold, serif=serif)


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int, max_lines: int) -> list[str]:
    words = " ".join(str(text or "").split()).split()
    if not words:
        return []
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = w if not cur else f"{cur} {w}"
        if _text_w(draw, cand, font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
                if len(lines) == max_lines:
                    lines[-1] = _fit_line(draw, lines[-1] + " " + w, font, max_w)
                    return lines
            cur = w
    if cur:
        lines.append(_fit_line(draw, cur, font, max_w))
    return lines[:max_lines]


def _format_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _fmt_diff(val: Any) -> str:
    if val is None or val == "":
        return "—"
    if isinstance(val, str):
        s = val.strip()
        if not s:
            return "—"
        try:
            num = float(s.replace(",", "."))
        except ValueError:
            return s
    else:
        try:
            num = float(val)
        except (TypeError, ValueError):
            return str(val)
    if num > 0:
        return f"+{num:.1f}" if abs(num - round(num)) > 0.05 else f"+{int(round(num))}"
    return f"{num:.1f}" if abs(num - round(num)) > 0.05 else f"{int(round(num))}"


def _fmt_rank(val: Any) -> str:
    if val is None or val == "":
        return ""
    s = str(val).strip()
    if not s:
        return ""
    return s if s.startswith("#") else f"#{s}"


def _save_jpeg(img: Image.Image, out_path: Path, quality: int = 92) -> None:
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, PAPER)
        bg.paste(rgba, mask=rgba.split()[-1])
        rgb = bg
    elif img.mode != "RGB":
        rgb = img.convert("RGB")
    else:
        rgb = img

    if rgb.size != (W, H):
        canvas = Image.new("RGB", (W, H), PAPER)
        ratio = min(W / rgb.width, H / rgb.height)
        nw = max(1, int(round(rgb.width * ratio)))
        nh = max(1, int(round(rgb.height * ratio)))
        resized = rgb.resize((nw, nh), RESAMPLE_LANCZOS)
        canvas.paste(resized, ((W - nw) // 2, (H - nh) // 2))
        rgb = canvas

    out_path.parent.mkdir(parents=True, exist_ok=True)
    rgb.save(out_path, format="JPEG", quality=quality, optimize=True, progressive=False)


def _clean_carousel_dir(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide_*.jpg"):
        old.unlink(missing_ok=True)


def _write_manifest(out_dir: Path, slot: str, target_date: str, slide_paths: list[Path]) -> None:
    manifest = {
        "slot": slot,
        "date": target_date,
        "format": "carousel_4x5",
        "width": W,
        "height": H,
        "slides": [p.name for p in slide_paths],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _new_chrome(kicker: str, date_label: str, idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), PAPER)
    draw = ImageDraw.Draw(img)

    # Línea de cabecera superior
    draw.rectangle((0, 0, W, 10), fill=ACCENT)

    f_kicker = _font(22, bold=True, serif=False)
    f_date = _font(22, bold=False, serif=False)
    draw.text((MARGIN, 52), kicker.upper(), font=f_kicker, fill=ACCENT)
    dw = _text_w(draw, date_label, f_date)
    draw.text((W - MARGIN - dw, 52), date_label, font=f_date, fill=MUTED)
    draw.line((MARGIN, 96, W - MARGIN, 96), fill=LINE, width=2)

    # Pie editorial con paginación
    draw.line((MARGIN, H - 92, W - MARGIN, H - 92), fill=LINE, width=2)
    f_foot = _font(21, bold=False, serif=False)
    f_brand = _font(21, bold=True, serif=True)
    draw.text((MARGIN, H - 66), "EL ACTA", font=f_brand, fill=INK)
    bw = _text_w(draw, "EL ACTA", f_brand)
    draw.text((MARGIN + bw + 14, H - 66), "· Datos verificados · Sin ruido", font=f_foot, fill=MUTED)

    page = f"{idx} / {total}"
    pw = _text_w(draw, page, _font(22, bold=True, serif=False))
    draw.text((W - MARGIN - pw, H - 67), page, font=_font(22, bold=True, serif=False), fill=INK)
    return img, draw


def _draw_shadow_card(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], radius: int = 20, fill: str = CARD_BG) -> None:
    x0, y0, x1, y1 = box
    draw.rounded_rectangle((x0 + 6, y0 + 8, x1 + 6, y1 + 8), radius=radius, fill=SHADOW)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=LINE, width=2)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    bg: str = SOFT_BG,
    fg: str = INK,
    size: int = 22,
    pad_x: int = 18,
    pad_y: int = 9,
) -> int:
    font = _font(size, bold=True, serif=False)
    tw = _text_w(draw, text, font)
    box_w = tw + pad_x * 2
    box_h = size + pad_y * 2
    draw.rounded_rectangle((x, y, x + box_w, y + box_h), radius=box_h // 2, fill=bg)
    draw.text((x + pad_x, y + pad_y - 2), text, font=font, fill=fg)
    return box_w


def _render_lupa_metrics_slide(lupa: dict[str, Any], date_label: str, idx: int, total: int, out_path: Path) -> None:
    img, draw = _new_chrome("EL ACTA · LA LUPA", date_label, idx, total)
    content_w = W - MARGIN * 2

    title = str(lupa.get("title") or "La lupa")
    subtitle = str(lupa.get("subtitle") or "")
    f_title = _shrink_font(draw, title, 58, 36, content_w, bold=True, serif=True)
    draw.text((MARGIN, 132), _fit_line(draw, title, f_title, content_w), font=f_title, fill=INK)
    if subtitle:
        draw.text((MARGIN, 206), _fit_line(draw, subtitle, _font(28, bold=False), content_w), font=_font(28, bold=False), fill=MUTED)

    # Tarjeta de cifra protagonista + barra
    hero_box = (MARGIN, 272, W - MARGIN, 616)
    _draw_shadow_card(draw, hero_box, radius=22, fill=CARD_BG)
    hero = str(lupa.get("hero") or "—")
    hero_sub = str(lupa.get("hero_sub") or "")
    f_hero = _shrink_font(draw, hero, 120, 68, content_w - 96, bold=True, serif=True)
    draw.text((MARGIN + 48, 314), hero, font=f_hero, fill=ACCENT)
    if hero_sub:
        draw.text(
            (MARGIN + 48, 456),
            _fit_line(draw, hero_sub, _font(30, bold=False), content_w - 96),
            font=_font(30, bold=False),
            fill=INK,
        )

    bar_raw = lupa.get("bar_pct")
    bar_label = str(lupa.get("bar_label") or "").strip()
    if bar_raw is not None:
        try:
            bar_pct = max(0.0, min(100.0, float(str(bar_raw).replace(",", "."))))
        except (TypeError, ValueError):
            bar_pct = None
        if bar_pct is not None:
            bx0, bx1 = MARGIN + 48, W - MARGIN - 48
            by = 538
            draw.rounded_rectangle((bx0, by, bx1, by + 26), radius=13, fill=SOFT_BG)
            fill_w = max(26, int(round((bx1 - bx0) * (bar_pct / 100.0))))
            draw.rounded_rectangle((bx0, by, min(bx1, bx0 + fill_w), by + 26), radius=13, fill=ACCENT)
            if bar_label:
                draw.text((bx0, by - 36), _fit_line(draw, bar_label, _font(23, bold=True), bx1 - bx0), font=_font(23, bold=True), fill=MUTED)

    # Rejilla 2x2 de métricas
    metrics = [m for m in (lupa.get("metrics") or []) if isinstance(m, dict)][:4]
    if metrics:
        draw.text((MARGIN, 668), "DESGLOSE VERIFICADO", font=_font(23, bold=True), fill=MUTED)
        gap = 28
        cell_w = (content_w - gap) // 2
        cell_h = 216
        top_y = 716
        for i, m in enumerate(metrics):
            col = i % 2
            row = i // 2
            cx0 = MARGIN + col * (cell_w + gap)
            cy0 = top_y + row * (cell_h + gap)
            _draw_shadow_card(draw, (cx0, cy0, cx0 + cell_w, cy0 + cell_h), radius=18, fill=CARD_BG)
            label = str(m.get("label") or "").upper()
            val = str(m.get("value") if m.get("value") is not None else "—")
            draw.text((cx0 + 34, cy0 + 38), _fit_line(draw, label, _font(22, bold=True), cell_w - 68), font=_font(22, bold=True), fill=MUTED)
            f_val = _shrink_font(draw, val, 60, 34, cell_w - 68, bold=True, serif=True)
            draw.text((cx0 + 34, cy0 + 96), _fit_line(draw, val, f_val, cell_w - 68), font=f_val, fill=INK)

    _save_jpeg(img, out_path)


def _render_lupa_note_slide(lupa: dict[str, Any], date_label: str, idx: int, total: int, out_path: Path) -> None:
    img, draw = _new_chrome("EL ACTA · LA LUPA", date_label, idx, total)
    content_w = W - MARGIN * 2

    kicker = str(lupa.get("kicker") or "LECTURA DEL DATO")
    _draw_pill(draw, MARGIN, 144, kicker, bg=HIGHLIGHT_BG, fg=ACCENT, size=21)

    headline = str(lupa.get("short_line") or lupa.get("title") or "").strip()
    f_head = _font(44, bold=True, serif=True)
    h_lines = _wrap_lines(draw, headline, f_head, content_w, 4)
    y = 232
    for ln in h_lines:
        draw.text((MARGIN, y), ln, font=f_head, fill=INK)
        y += 58

    draw.line((MARGIN, y + 24, MARGIN + 160, y + 24), fill=ACCENT, width=5)

    note_box_y0 = max(y + 68, 520)
    note_box_y1 = 1090
    _draw_shadow_card(draw, (MARGIN, note_box_y0, W - MARGIN, note_box_y1), radius=22, fill=CARD_BG)
    draw.text((MARGIN + 44, note_box_y0 + 40), "CONTEXTO NUMÉRICO", font=_font(22, bold=True), fill=MUTED)

    note_text = str(lupa.get("note") or "").strip()
    f_note = _font(32, bold=False, serif=False)
    n_lines = _wrap_lines(draw, note_text, f_note, content_w - 88, 9)
    ny = note_box_y0 + 96
    for ln in n_lines:
        draw.text((MARGIN + 44, ny), ln, font=f_note, fill=INK)
        ny += 48

    # Meta del protagonista
    meta_parts = []
    if lupa.get("team"):
        meta_parts.append(str(lupa["team"]))
    if lupa.get("jersey") not in (None, ""):
        meta_parts.append(f"#{lupa['jersey']}")
    if lupa.get("subtitle"):
        meta_parts.append(str(lupa["subtitle"]))
    if meta_parts:
        draw.text((MARGIN, 1140), " · ".join(meta_parts), font=_font(25, bold=True), fill=INK)
    draw.text(
        (MARGIN, 1184),
        "Ficha completa y datos de la jornada en el enlace de la descripción.",
        font=_font(23, bold=False),
        fill=MUTED,
    )
    _save_jpeg(img, out_path)


def _render_previa_featured_slide(
    previa: dict[str, Any], featured: dict[str, Any], date_label: str, idx: int, total: int, out_path: Path
) -> None:
    tz_label = str(previa.get("tz_label") or featured.get("tz_label") or "CET")
    img, draw = _new_chrome(f"EL ACTA · LA PREVIA ({tz_label})", date_label, idx, total)
    content_w = W - MARGIN * 2

    _draw_pill(draw, MARGIN, 138, "PARTIDO DESTACADO", bg=HIGHLIGHT_BG, fg=ACCENT, size=22)
    tipoff = str(featured.get("tipoff_cet") or "—")
    tip_pill = f"Tip-off {tipoff} {tz_label}"
    tw = _text_w(draw, tip_pill, _font(22, bold=True)) + 36
    _draw_pill(draw, W - MARGIN - tw, 138, tip_pill, bg=INK, fg=PAPER, size=22)

    away_code = str(featured.get("away") or "")
    home_code = str(featured.get("home") or "")
    matchup = f"{away_code}  vs  {home_code}"
    f_match = _shrink_font(draw, matchup, 92, 54, content_w, bold=True, serif=True)
    mw = _text_w(draw, matchup, f_match)
    draw.text(((W - mw) // 2, 232), matchup, font=f_match, fill=INK)

    sub = f"{featured.get('away_name', away_code)} en {featured.get('home_name', home_code)}"
    f_sub = _shrink_font(draw, sub, 28, 20, content_w, bold=False)
    sw = _text_w(draw, sub, f_sub)
    draw.text(((W - sw) // 2, 348), sub, font=f_sub, fill=MUTED)

    gap = 32
    card_w = (content_w - gap) // 2
    cy0, cy1 = 428, 1142
    sides = [
        ("away", "VISITANTE", MARGIN),
        ("home", "LOCAL", MARGIN + card_w + gap),
    ]
    for prefix, role, cx0 in sides:
        _draw_shadow_card(draw, (cx0, cy0, cx0 + card_w, cy1), radius=22, fill=CARD_BG)
        draw.text((cx0 + 36, cy0 + 36), role, font=_font(21, bold=True), fill=ACCENT if prefix == "home" else MUTED)
        code = str(featured.get(prefix) or "")
        name = str(featured.get(f"{prefix}_name") or code)
        draw.text((cx0 + 36, cy0 + 78), code, font=_font(54, bold=True, serif=True), fill=INK)
        draw.text(
            (cx0 + 36, cy0 + 148),
            _fit_line(draw, name, _font(26, bold=False), card_w - 72),
            font=_font(26, bold=False),
            fill=MUTED,
        )
        draw.line((cx0 + 36, cy0 + 204, cx0 + card_w - 36, cy0 + 204), fill=LINE, width=2)

        rows = [
            ("Récord", str(featured.get(f"{prefix}_record") or "—")),
            ("Puesto", _fmt_rank(featured.get(f"{prefix}_rank")) or "—"),
            ("Dif. pts", _fmt_diff(featured.get(f"{prefix}_diff"))),
            ("Últimos 10", str(featured.get(f"{prefix}_l10") or "—")),
            ("Racha", str(featured.get(f"{prefix}_streak") or "—")),
        ]
        ry = cy0 + 238
        for lbl, val in rows:
            draw.text((cx0 + 36, ry), lbl, font=_font(24, bold=False), fill=MUTED)
            vw = _text_w(draw, val, _font(30, bold=True))
            draw.text((cx0 + card_w - 36 - vw, ry - 4), val, font=_font(30, bold=True), fill=INK)
            ry += 90

    games_count = int(previa.get("games_count", len(previa.get("games") or [])))
    foot_note = f"{games_count} partidos programados esta madrugada · Todos los horarios en {tz_label}"
    fw = _text_w(draw, foot_note, _font(23, bold=False))
    draw.text(((W - fw) // 2, 1184), foot_note, font=_font(23, bold=False), fill=MUTED)
    _save_jpeg(img, out_path)


def _render_previa_agenda_slide(
    previa: dict[str, Any],
    chunk: list[dict[str, Any]],
    featured_id: str,
    title: str,
    date_label: str,
    idx: int,
    total: int,
    out_path: Path,
) -> None:
    tz_label = str(previa.get("tz_label") or "CET")
    img, draw = _new_chrome(f"EL ACTA · LA PREVIA ({tz_label})", date_label, idx, total)
    content_w = W - MARGIN * 2

    draw.text((MARGIN, 128), title, font=_font(50, bold=True, serif=True), fill=INK)
    draw.text((MARGIN, 194), f"Horarios en {tz_label} · Visitante @ Local", font=_font(24, bold=False), fill=MUTED)

    top_y = 258
    row_h = min(92, max(76, 940 // max(1, len(chunk))))
    for r_i, g in enumerate(chunk):
        ry0 = top_y + r_i * row_h
        ry1 = ry0 + row_h - 10
        is_feat = bool(featured_id) and str(g.get("game_id") or "") == featured_id
        bg = HIGHLIGHT_BG if is_feat else CARD_BG
        draw.rounded_rectangle((MARGIN, ry0, W - MARGIN, ry1), radius=14, fill=bg, outline=ACCENT if is_feat else LINE, width=2)
        if is_feat:
            draw.rounded_rectangle((MARGIN, ry0, MARGIN + 10, ry1), radius=6, fill=ACCENT)

        tip = str(g.get("tipoff_cet") or "—")
        draw.text((MARGIN + 28, ry0 + (ry1 - ry0) // 2 - 15), tip, font=_font(28, bold=True), fill=ACCENT if is_feat else INK)

        away = str(g.get("away") or "")
        home = str(g.get("home") or "")
        match = f"{away}  @  {home}"
        draw.text((MARGIN + 170, ry0 + (ry1 - ry0) // 2 - 17), match, font=_font(31, bold=True, serif=True), fill=INK)

        recs = f"{g.get('away_record', '—')}  ·  {g.get('home_record', '—')}"
        rw = _text_w(draw, recs, _font(25, bold=False))
        draw.text((W - MARGIN - 28 - rw, ry0 + (ry1 - ry0) // 2 - 14), recs, font=_font(25, bold=False), fill=MUTED)

        if is_feat:
            tag = "DESTACADO"
            draw.text((MARGIN + 470, ry0 + (ry1 - ry0) // 2 - 12), tag, font=_font(20, bold=True), fill=ACCENT)

    _save_jpeg(img, out_path)


def _render_previa_duels_slide(
    previa: dict[str, Any], duels: list[dict[str, Any]], date_label: str, idx: int, total: int, out_path: Path
) -> None:
    tz_label = str(previa.get("tz_label") or "CET")
    img, draw = _new_chrome(f"EL ACTA · LA PREVIA ({tz_label})", date_label, idx, total)
    content_w = W - MARGIN * 2

    draw.text((MARGIN, 128), "Otros duelos a seguir", font=_font(50, bold=True, serif=True), fill=INK)
    draw.text((MARGIN, 194), "Selección por nivel combinado y balance en la clasificación", font=_font(24, bold=False), fill=MUTED)

    y = 268
    card_h = 282
    gap = 34
    for g in duels[:3]:
        _draw_shadow_card(draw, (MARGIN, y, W - MARGIN, y + card_h), radius=20, fill=CARD_BG)
        tip = f"{g.get('tipoff_cet', '—')} {tz_label}"
        _draw_pill(draw, MARGIN + 34, y + 32, tip, bg=INK, fg=PAPER, size=21)

        away = str(g.get("away") or "")
        home = str(g.get("home") or "")
        title = f"{away}  @  {home}"
        draw.text((MARGIN + 34, y + 98), title, font=_font(54, bold=True, serif=True), fill=INK)

        names = f"{g.get('away_name', away)} vs {g.get('home_name', home)}"
        draw.text(
            (MARGIN + 34, y + 170),
            _fit_line(draw, names, _font(25, bold=False), content_w - 68),
            font=_font(25, bold=False),
            fill=MUTED,
        )

        a_meta = f"{away}: {g.get('away_record', '—')} ({_fmt_rank(g.get('away_rank')) or '—'}) · Dif {_fmt_diff(g.get('away_diff'))}"
        h_meta = f"{home}: {g.get('home_record', '—')} ({_fmt_rank(g.get('home_rank')) or '—'}) · Dif {_fmt_diff(g.get('home_diff'))}"
        draw.line((MARGIN + 34, y + 218, W - MARGIN - 34, y + 218), fill=LINE, width=2)
        draw.text((MARGIN + 34, y + 234), _fit_line(draw, a_meta, _font(22, bold=True), (content_w - 92) // 2), font=_font(22, bold=True), fill=INK)
        hw = _text_w(draw, h_meta, _font(22, bold=True))
        draw.text(
            (max(MARGIN + content_w // 2, W - MARGIN - 34 - hw), y + 234),
            _fit_line(draw, h_meta, _font(22, bold=True), (content_w - 92) // 2),
            font=_font(22, bold=True),
            fill=INK,
        )
        y += card_h + gap

    _save_jpeg(img, out_path)


def build_daily_carousel(slate_date: str) -> list[Path]:
    social_dir = CONTENT_DIR / "nba" / slate_date / "social"
    pngs = sorted(social_dir.glob("slide_*.png"))
    if not pngs:
        raise FileNotFoundError(f"No se encontraron láminas slide_*.png en {social_dir}")
    out_dir = social_dir / "carousel"
    _clean_carousel_dir(out_dir)
    out_paths: list[Path] = []
    for idx, src in enumerate(pngs, 1):
        dst = out_dir / f"slide_{idx:02d}.jpg"
        with Image.open(src) as im:
            _save_jpeg(im, dst)
        out_paths.append(dst)
    _write_manifest(out_dir, "daily", slate_date, out_paths)
    return out_paths


def build_lupa_carousel(slate_date: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / slate_date / "lupa"
    json_path = slot_dir / "lupa.json"
    if not json_path.exists():
        raise FileNotFoundError(f"No existe {json_path}")
    lupa = json.loads(json_path.read_text(encoding="utf-8"))
    date_label = str(lupa.get("date_es") or _format_date_es(slate_date))
    card_path = slot_dir / "lupa_card.png"

    out_dir = slot_dir / "carousel"
    _clean_carousel_dir(out_dir)
    out_paths: list[Path] = []

    has_card = card_path.exists()
    total = 3 if has_card else 2
    idx = 1

    if has_card:
        p1 = out_dir / f"slide_{idx:02d}.jpg"
        with Image.open(card_path) as im:
            _save_jpeg(im, p1)
        out_paths.append(p1)
        idx += 1

    p_metrics = out_dir / f"slide_{idx:02d}.jpg"
    _render_lupa_metrics_slide(lupa, date_label, idx, total, p_metrics)
    out_paths.append(p_metrics)
    idx += 1

    p_note = out_dir / f"slide_{idx:02d}.jpg"
    _render_lupa_note_slide(lupa, date_label, idx, total, p_note)
    out_paths.append(p_note)

    _write_manifest(out_dir, "lupa", slate_date, out_paths)
    return out_paths


def build_previa_carousel(preview_date: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / "_previews" / preview_date
    json_path = slot_dir / "previa.json"
    if not json_path.exists():
        raise FileNotFoundError(f"No existe {json_path}")
    previa = json.loads(json_path.read_text(encoding="utf-8"))
    games = [g for g in (previa.get("games") or []) if isinstance(g, dict)]
    games_count = int(previa.get("games_count", len(games)))
    if games_count == 0 or not games:
        print(f"[OMITIDO] Sin partidos en previa {preview_date}; no se genera carrusel.")
        return []

    featured = previa.get("featured") if isinstance(previa.get("featured"), dict) else games[0]
    featured_id = str(featured.get("game_id") or "")
    card_path = slot_dir / "previa_card.png"
    display_date = str(previa.get("display_date_es") or _format_date_es(preview_date))
    date_label = f"Madrugada {display_date}"
    tz_label = str(previa.get("tz_label") or "CET")

    chunks = [games[i : i + 10] for i in range(0, len(games), 10)]
    others = [g for g in games if str(g.get("game_id") or "") != featured_id]
    others.sort(key=lambda g: float(g.get("match_score") or 0.0), reverse=True)
    duels = others[:3]

    has_card = card_path.exists()
    has_duels = len(duels) >= 2
    total = (1 if has_card else 0) + 1 + len(chunks) + (1 if has_duels else 0)

    out_dir = slot_dir / "carousel"
    _clean_carousel_dir(out_dir)
    out_paths: list[Path] = []
    idx = 1

    if has_card:
        p_card = out_dir / f"slide_{idx:02d}.jpg"
        with Image.open(card_path) as im:
            _save_jpeg(im, p_card)
        out_paths.append(p_card)
        idx += 1

    p_feat = out_dir / f"slide_{idx:02d}.jpg"
    _render_previa_featured_slide(previa, featured, date_label, idx, total, p_feat)
    out_paths.append(p_feat)
    idx += 1

    for c_i, chunk in enumerate(chunks, 1):
        ag_title = f"Agenda {tz_label}" if len(chunks) == 1 else f"Agenda {tz_label} ({c_i}/{len(chunks)})"
        p_ag = out_dir / f"slide_{idx:02d}.jpg"
        _render_previa_agenda_slide(previa, chunk, featured_id, ag_title, date_label, idx, total, p_ag)
        out_paths.append(p_ag)
        idx += 1

    if has_duels:
        p_duels = out_dir / f"slide_{idx:02d}.jpg"
        _render_previa_duels_slide(previa, duels, date_label, idx, total, p_duels)
        out_paths.append(p_duels)

    _write_manifest(out_dir, "previa", preview_date, out_paths)
    return out_paths


def _load_portrait_safe(person_id: int) -> Image.Image | None:
    if not person_id:
        return None
    credits_path = Path("sports/nba/media/credits.json")
    players_dir = Path("sports/nba/media/players")
    if not credits_path.is_file() or not players_dir.is_dir():
        return None
    try:
        credits = json.loads(credits_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    info = credits.get(str(person_id))
    if not isinstance(info, dict) or not info.get("file"):
        return None
    fp = players_dir / str(info["file"])
    if not fp.is_file():
        return None
    try:
        with Image.open(fp) as im:
            return im.convert("RGBA")
    except Exception:
        return None


def build_historico_carousel(slate_date: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / slate_date / "historico"
    json_path = slot_dir / "historico.json"
    if not json_path.is_file():
        return []
    data = json.loads(json_path.read_text(encoding="utf-8"))
    if not data.get("triggered"):
        return []

    date_label = _format_date_es(str(data.get("slate_date") or slate_date))
    label = str(data.get("label") or "ANOMALÍA")
    out_dir = slot_dir / "carousel"
    _clean_carousel_dir(out_dir)

    # Lámina 1: portada con retrato seguro (si existe) y cifra protagonista
    img1, draw1 = _new_chrome(f"EL ACTA · {label}", date_label, 1, 2)
    content_w = W - MARGIN * 2
    _draw_pill(draw1, MARGIN, 136, f"REGISTRO {label}", bg=HIGHLIGHT_BG, fg=ACCENT, size=22)

    title = str(data.get("title") or "")
    subtitle = str(data.get("subtitle") or "")
    f_title = _shrink_font(draw1, title, 64, 38, content_w, bold=True, serif=True)
    draw1.text((MARGIN, 212), _fit_line(draw1, title, f_title, content_w), font=f_title, fill=INK)
    if subtitle:
        draw1.text((MARGIN, 294), _fit_line(draw1, subtitle, _font(28, bold=False), content_w), font=_font(28, bold=False), fill=MUTED)

    portrait = _load_portrait_safe(int(data.get("person_id") or 0))
    hero_x = MARGIN
    if portrait is not None:
        box = (MARGIN, 368, MARGIN + 300, 748)
        _draw_shadow_card(draw1, box, radius=20, fill=CARD_BG)
        ratio = max(292 / max(1, portrait.width), 372 / max(1, portrait.height))
        nw = max(1, int(round(portrait.width * ratio)))
        nh = max(1, int(round(portrait.height * ratio)))
        resized = portrait.resize((nw, nh), RESAMPLE_LANCZOS)
        crop = resized.crop((max(0, (nw - 292) // 2), 0, min(nw, (nw - 292) // 2 + 292), min(nh, 372)))
        img1.paste(crop, (MARGIN + 4, 372), crop)
        hero_x = MARGIN + 340

    hero = str(data.get("hero") or "—")
    hero_sub = str(data.get("hero_sub") or "")
    f_hero = _shrink_font(draw1, hero, 126 if portrait is None else 96, 60, W - MARGIN - hero_x, bold=True, serif=True)
    draw1.text((hero_x, 420), hero, font=f_hero, fill=ACCENT)
    if hero_sub:
        h_lines = _wrap_lines(draw1, hero_sub, _font(28, bold=False), W - MARGIN - hero_x, 3)
        hy = 568 if portrait is not None else 592
        for ln in h_lines:
            draw1.text((hero_x, hy), ln, font=_font(28, bold=False), fill=INK)
            hy += 40

    _draw_shadow_card(draw1, (MARGIN, 816, W - MARGIN, 1140), radius=22, fill=CARD_BG)
    draw1.text((MARGIN + 40, 860), "LECTURA", font=_font(22, bold=True), fill=MUTED)
    hl_lines = _wrap_lines(draw1, str(data.get("headline") or ""), _font(42, bold=True, serif=True), content_w - 80, 3)
    hy = 916
    for ln in hl_lines:
        draw1.text((MARGIN + 40, hy), ln, font=_font(42, bold=True, serif=True), fill=INK)
        hy += 56

    p1 = out_dir / "slide_01.jpg"
    _save_jpeg(img1, p1)

    # Lámina 2: desglose 2x2 + nota verificada
    img2, draw2 = _new_chrome(f"EL ACTA · {label}", date_label, 2, 2)
    draw2.text((MARGIN, 136), "DESGLOSE VERIFICADO", font=_font(24, bold=True), fill=MUTED)
    metrics = [m for m in (data.get("metrics") or []) if isinstance(m, dict)][:4]
    gap = 28
    cell_w = (content_w - gap) // 2
    cell_h = 216
    for i, m in enumerate(metrics):
        col = i % 2
        row = i // 2
        cx0 = MARGIN + col * (cell_w + gap)
        cy0 = 188 + row * (cell_h + gap)
        _draw_shadow_card(draw2, (cx0, cy0, cx0 + cell_w, cy0 + cell_h), radius=18, fill=CARD_BG)
        draw2.text((cx0 + 34, cy0 + 38), _fit_line(draw2, str(m.get("label") or "").upper(), _font(22, bold=True), cell_w - 68), font=_font(22, bold=True), fill=MUTED)
        val = str(m.get("value") or "—")
        f_val = _shrink_font(draw2, val, 58, 34, cell_w - 68, bold=True, serif=True)
        draw2.text((cx0 + 34, cy0 + 96), _fit_line(draw2, val, f_val, cell_w - 68), font=f_val, fill=INK)

    _draw_shadow_card(draw2, (MARGIN, 712, W - MARGIN, 1136), radius=22, fill=CARD_BG)
    draw2.text((MARGIN + 40, 756), "CONTEXTO DEL REGISTRO", font=_font(22, bold=True), fill=MUTED)
    n_lines = _wrap_lines(draw2, str(data.get("note") or ""), _font(32, bold=False), content_w - 80, 6)
    ny = 816
    for ln in n_lines:
        draw2.text((MARGIN + 40, ny), ln, font=_font(32, bold=False), fill=INK)
        ny += 48

    p2 = out_dir / "slide_02.jpg"
    _save_jpeg(img2, p2)

    paths = [p1, p2]
    _write_manifest(out_dir, "historico", slate_date, paths)
    return paths




def _fmt_signed_es(val: Any) -> str:
    try:
        n = float(val)
    except Exception:
        return "0"
    if n > 0:
        return f"+{int(n)}" if n.is_integer() else f"+{n:.1f}".replace(".", ",")
    if n < 0:
        return f"−{int(abs(n))}" if n.is_integer() else f"−{abs(n):.1f}".replace(".", ",")
    return "0"


def _paste_portrait_box(img: Image.Image, draw: ImageDraw.ImageDraw, person_id: int, box: tuple[int, int, int, int]) -> bool:
    portrait = _load_portrait_safe(person_id)
    if portrait is None:
        return False
    x0, y0, x1, y1 = box
    tw, th = x1 - x0, y1 - y0
    pw, ph = portrait.size
    if pw <= 0 or ph <= 0:
        return False
    scale = max(tw / pw, th / ph)
    nw, nh = max(tw, int(pw * scale)), max(th, int(ph * scale))
    resized = portrait.resize((nw, nh), RESAMPLE_LANCZOS)
    ox = (nw - tw) // 2
    oy = min(max(0, int((nh - th) * 0.15)), max(0, nh - th))
    crop = resized.crop((ox, oy, ox + tw, oy + th)).convert("RGB")
    mask = Image.new("L", (tw, th), 0)
    md = ImageDraw.Draw(mask)
    md.rounded_rectangle((0, 0, tw, th), radius=24, fill=255)
    img.paste(crop, (x0, y0), mask)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=24, outline=LINE, width=2)
    return True


def build_balance_carousel(week_end: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / "_weekly" / week_end
    json_path = slot_dir / "balance.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"No existe {json_path} (ejecuta sports.nba.balance_semanal --date {week_end})")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    date_label = str(data.get("display_range_es") or _format_date_es(week_end))
    out_dir = slot_dir / "carousel"
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_carousel_dir(out_dir)

    total = 5
    paths: list[Path] = []
    inner_w = W - 2 * MARGIN

    # ---- Slide 1: Portada ----
    img, draw = _new_chrome("EL ACTA · BALANCE SEMANAL", date_label, 1, total)
    _draw_shadow_card(draw, (MARGIN, 180, W - MARGIN, 1210), radius=24, fill=CARD_BG)
    draw.rounded_rectangle((MARGIN, 180, W - MARGIN, 192), radius=4, fill=ACCENT)

    _draw_pill(draw, MARGIN + 48, 228, str(data.get("window_label") or "7/7 jornadas").upper(), bg=HIGHLIGHT_BG, fg=ACCENT, size=22)
    draw.text((MARGIN + 48, 302), "Balance de", font=_font(76, bold=True, serif=True), fill=INK)
    draw.text((MARGIN + 48, 386), "la semana", font=_font(76, bold=True, serif=True), fill=ACCENT)
    draw.line((MARGIN + 48, 492, W - MARGIN - 48, 492), fill=LINE, width=2)

    avg_str = f"{float(data.get('avg_total_pts', 0.0)):.1f}".replace(".", ",")
    kpis = [
        ("PARTIDOS", str(data.get("games_count", 0))),
        ("MEDIA PTS", avg_str),
        ("FINALES ≤5", str(data.get("close_games", 0))),
    ]
    gap = 20
    kw = (inner_w - 96 - gap * 2) // 3
    for i, (lbl, val) in enumerate(kpis):
        kx0 = MARGIN + 48 + i * (kw + gap)
        draw.rounded_rectangle((kx0, 526, kx0 + kw, 706), radius=18, fill=SOFT_BG, outline=LINE, width=2)
        vf = _font(58, bold=True, serif=True)
        vw = _text_w(draw, val, vf)
        draw.text((kx0 + (kw - vw) / 2, 560), val, font=vf, fill=INK)
        lf = _font(21, bold=True, serif=False)
        lw = _text_w(draw, lbl, lf)
        draw.text((kx0 + (kw - lw) / 2, 646), lbl, font=lf, fill=MUTED)

    cg = data.get("closest_game") or {}
    bg = data.get("biggest_margin_game") or {}
    info_y = 742
    if cg:
        draw.rounded_rectangle((MARGIN + 48, info_y, W - MARGIN - 48, info_y + 106), radius=16, fill=HIGHLIGHT_BG, outline=LINE, width=1)
        draw.text((MARGIN + 76, info_y + 18), "PARTIDO MÁS AJUSTADO", font=_font(20, bold=True), fill=ACCENT)
        line_cg = f"{cg['away']} {cg['away_score']} – {cg['home_score']} {cg['home']}  ·  margen {cg['margin']} pt"
        draw.text((MARGIN + 76, info_y + 52), _fit_line(draw, line_cg, _font(30, bold=True), inner_w - 150), font=_font(30, bold=True), fill=INK)
        info_y += 124
    if bg:
        draw.rounded_rectangle((MARGIN + 48, info_y, W - MARGIN - 48, info_y + 106), radius=16, fill=SOFT_BG, outline=LINE, width=1)
        draw.text((MARGIN + 76, info_y + 18), "MAYOR MARGEN DE LA VENTANA", font=_font(20, bold=True), fill=MUTED)
        line_bg = f"{bg['away']} {bg['away_score']} – {bg['home_score']} {bg['home']}  ·  +{bg['margin']} pts"
        draw.text((MARGIN + 76, info_y + 52), _fit_line(draw, line_bg, _font(30, bold=True), inner_w - 150), font=_font(30, bold=True), fill=INK)
        info_y += 128

    note_lines = _wrap_lines(draw, str(data.get("note") or ""), _font(26, bold=False), inner_w - 96, 4)
    ny = info_y + 16
    for ln in note_lines:
        draw.text((MARGIN + 48, ny), ln, font=_font(26, bold=False), fill=MUTED)
        ny += 38

    p1 = out_dir / "slide_01.jpg"
    _save_jpeg(img, p1)
    paths.append(p1)

    # ---- Slide 2: Pico de la semana ----
    hero = data.get("hero_performance") or {}
    img, draw = _new_chrome("EL ACTA · PICO SEMANAL", date_label, 2, total)
    _draw_shadow_card(draw, (MARGIN, 180, W - MARGIN, 1210), radius=24, fill=CARD_BG)
    draw.rounded_rectangle((MARGIN, 180, W - MARGIN, 192), radius=4, fill=ACCENT)

    _draw_pill(draw, MARGIN + 48, 226, "MEJOR ACTUACIÓN", bg=HIGHLIGHT_BG, fg=ACCENT, size=22)
    h_name = str(hero.get("name") or "—")
    h_meta = f"{hero.get('team', '')} vs {hero.get('opp', '')}  ·  {hero.get('slate_date', '')}"
    has_pic = _paste_portrait_box(img, draw, int(hero.get("person_id") or 0), (W - MARGIN - 318, 232, W - MARGIN - 48, 560))

    text_max = inner_w - (370 if has_pic else 96)
    name_lines = _wrap_lines(draw, h_name, _font(54, bold=True, serif=True), text_max, 2)
    yy = 304
    for ln in name_lines:
        draw.text((MARGIN + 48, yy), ln, font=_font(54, bold=True, serif=True), fill=INK)
        yy += 62
    draw.text((MARGIN + 48, yy + 10), _fit_line(draw, h_meta, _font(26, bold=True), text_max), font=_font(26, bold=True), fill=MUTED)

    draw.line((MARGIN + 48, 606, W - MARGIN - 48, 606), fill=LINE, width=2)

    stat_boxes = [
        ("PUNTOS", str(hero.get("pts", 0)), ACCENT),
        ("REBOTES", str(hero.get("reb", 0)), INK),
        ("ASIST.", str(hero.get("ast", 0)), INK),
    ]
    for i, (lbl, val, col) in enumerate(stat_boxes):
        bx0 = MARGIN + 48 + i * (kw + gap)
        draw.rounded_rectangle((bx0, 644, bx0 + kw, 858), radius=20, fill=SOFT_BG, outline=LINE, width=2)
        vf = _font(82, bold=True, serif=True)
        vw = _text_w(draw, val, vf)
        draw.text((bx0 + (kw - vw) / 2, 682), val, font=vf, fill=col)
        lf = _font(22, bold=True)
        lw = _text_w(draw, lbl, lf)
        draw.text((bx0 + (kw - lw) / 2, 796), lbl, font=lf, fill=MUTED)

    px = MARGIN + 48
    pills = []
    if hero.get("fg"):
        pills.append(f"TC {hero['fg']}")
    if hero.get("tp"):
        pills.append(f"3PT {hero['tp']}")
    pills.append(f"± {_fmt_signed_es(hero.get('plus_minus', 0))}")
    pills.append("VICTORIA" if hero.get("won") else "DERROTA")
    for ptxt in pills:
        bw = _draw_pill(draw, px, 898, ptxt, bg=HIGHLIGHT_BG if "VICTORIA" in ptxt else SOFT_BG, fg=ACCENT if "VICTORIA" in ptxt else INK, size=23, pad_x=20, pad_y=11)
        px += bw + 14

    hl_lines = _wrap_lines(draw, str(data.get("headline") or ""), _font(32, bold=True, serif=True), inner_w - 96, 4)
    hy = 994
    for ln in hl_lines:
        draw.text((MARGIN + 48, hy), ln, font=_font(32, bold=True, serif=True), fill=INK)
        hy += 44

    p2 = out_dir / "slide_02.jpg"
    _save_jpeg(img, p2)
    paths.append(p2)

    # ---- Slide 3: Top 5 actuaciones ----
    img, draw = _new_chrome("EL ACTA · TOP 5 ACTUACIONES", date_label, 3, total)
    draw.text((MARGIN, 184), "Las 5 líneas más fuertes", font=_font(48, bold=True, serif=True), fill=INK)
    ry = 264
    for rank, rec in enumerate(data.get("top_single_games") or [], 1):
        _draw_shadow_card(draw, (MARGIN, ry, W - MARGIN, ry + 162), radius=18, fill=CARD_BG)
        if rank == 1:
            draw.rounded_rectangle((MARGIN, ry, MARGIN + 10, ry + 162), radius=4, fill=ACCENT)
        rf = _font(42, bold=True, serif=True)
        draw.text((MARGIN + 34, ry + 54), f"#{rank}", font=rf, fill=ACCENT if rank == 1 else MUTED)
        nm = _fit_line(draw, str(rec.get("name") or ""), _font(33, bold=True), 440)
        draw.text((MARGIN + 118, ry + 34), nm, font=_font(33, bold=True), fill=INK)
        meta = f"{rec.get('team', '')} vs {rec.get('opp', '')}  ·  {rec.get('slate_date', '')}  ·  {'V' if rec.get('won') else 'D'}"
        draw.text((MARGIN + 118, ry + 84), _fit_line(draw, meta, _font(23, bold=False), 440), font=_font(23, bold=False), fill=MUTED)
        line_main = f"{rec.get('pts', 0)} / {rec.get('reb', 0)} / {rec.get('ast', 0)}"
        mf = _font(36, bold=True, serif=True)
        mw = _text_w(draw, line_main, mf)
        draw.text((W - MARGIN - 34 - mw, ry + 34), line_main, font=mf, fill=INK)
        sub_r = f"TC {rec.get('fg') or '—'}  ·  ±{_fmt_signed_es(rec.get('plus_minus', 0))}"
        sf = _font(22, bold=True)
        sw = _text_w(draw, sub_r, sf)
        draw.text((W - MARGIN - 34 - sw, ry + 90), sub_r, font=sf, fill=ACCENT if int(rec.get("plus_minus") or 0) > 0 else MUTED)
        ry += 188

    p3 = out_dir / "slide_03.jpg"
    _save_jpeg(img, p3)
    paths.append(p3)

    # ---- Slide 4: Equipos + constancia ----
    img, draw = _new_chrome("EL ACTA · EQUIPOS Y PULSO", date_label, 4, total)
    draw.text((MARGIN, 182), "Mejores equipos de la ventana", font=_font(42, bold=True, serif=True), fill=INK)
    _draw_shadow_card(draw, (MARGIN, 252, W - MARGIN, 690), radius=20, fill=CARD_BG)
    ty = 280
    for i, t in enumerate(data.get("top_teams") or [], 1):
        if i > 1:
            draw.line((MARGIN + 36, ty - 8, W - MARGIN - 36, ty - 8), fill=LINE, width=1)
        draw.text((MARGIN + 38, ty + 14), f"{i}.", font=_font(28, bold=True, serif=True), fill=ACCENT if i == 1 else MUTED)
        draw.text((MARGIN + 92, ty + 12), f"{t['tricode']}  ·  {t['name']}", font=_font(30, bold=True), fill=INK)
        rec_s = f"{t['record']}   ({_fmt_signed_es(t['diff'])})"
        rf = _font(30, bold=True)
        rw = _text_w(draw, rec_s, rf)
        draw.text((W - MARGIN - 38 - rw, ty + 12), rec_s, font=rf, fill=ACCENT if t["diff"] > 0 else INK)
        ty += 80

    draw.text((MARGIN, 732), "Más presencias en el Top 15 diario", font=_font(38, bold=True, serif=True), fill=INK)
    _draw_shadow_card(draw, (MARGIN, 798, W - MARGIN, 1212), radius=20, fill=CARD_BG)
    fy = 824
    for i, a in enumerate(data.get("top_frequent") or [], 1):
        if i > 1:
            draw.line((MARGIN + 36, fy - 8, W - MARGIN - 36, fy - 8), fill=LINE, width=1)
        nm = _fit_line(draw, f"{a['name']} ({a['team']})", _font(28, bold=True), 560)
        draw.text((MARGIN + 38, fy + 10), nm, font=_font(28, bold=True), fill=INK)
        badge = f"{a['top15_count']}× Top 15" + (f" · {a['mvp_count']} MVP" if a.get("mvp_count") else "")
        bf = _font(24, bold=True)
        bw = _text_w(draw, badge, bf)
        draw.text((W - MARGIN - 38 - bw, fy + 14), badge, font=bf, fill=ACCENT if a.get("mvp_count") else MUTED)
        fy += 74

    p4 = out_dir / "slide_04.jpg"
    _save_jpeg(img, p4)
    paths.append(p4)

    # ---- Slide 5: Clasificación + movimientos ----
    img, draw = _new_chrome("EL ACTA · CLASIFICACIÓN", date_label, 5, total)
    draw.text((MARGIN, 182), f"Foto al cierre ({data.get('standings_snapshot_date', week_end)})", font=_font(40, bold=True, serif=True), fill=INK)
    col_gap = 28
    col_w = (inner_w - col_gap) // 2
    for ci, (ctitle, rows) in enumerate((("ESTE · TOP 5", data.get("east_top5") or []), ("OESTE · TOP 5", data.get("west_top5") or []))):
        cx0 = MARGIN + ci * (col_w + col_gap)
        _draw_shadow_card(draw, (cx0, 256, cx0 + col_w, 790), radius=20, fill=CARD_BG)
        draw.rounded_rectangle((cx0, 256, cx0 + col_w, 268), radius=4, fill=ACCENT if ci == 0 else INK)
        draw.text((cx0 + 28, 290), ctitle, font=_font(24, bold=True), fill=ACCENT if ci == 0 else INK)
        ry2 = 348
        for r in rows:
            draw.line((cx0 + 26, ry2 - 10, cx0 + col_w - 26, ry2 - 10), fill=LINE, width=1)
            draw.text((cx0 + 28, ry2 + 12), f"{r['rank']}. {r['tricode']}", font=_font(30, bold=True), fill=INK)
            rs = f"{r['w']}-{r['l']}  {r['streak']}"
            rf = _font(26, bold=True)
            rw = _text_w(draw, rs, rf)
            draw.text((cx0 + col_w - 28 - rw, ry2 + 15), rs, font=rf, fill=MUTED)
            ry2 += 86

    draw.text((MARGIN, 830), "Mayores movimientos de puesto", font=_font(34, bold=True, serif=True), fill=INK)
    _draw_shadow_card(draw, (MARGIN, 888, W - MARGIN, 1212), radius=20, fill=CARD_BG)
    up = data.get("movers_up") or []
    down = data.get("movers_down") or []
    if not up and not down:
        msg = "Se comparan puestos cuando la ventana tiene al menos 2 jornadas distintas."
        draw.text((MARGIN + 40, 1020), _fit_line(draw, msg, _font(26), inner_w - 80), font=_font(26), fill=MUTED)
    else:
        for ci, (lbl, items, col) in enumerate((("SUBEN", up, ACCENT), ("BAJAN", down, INK))):
            cx0 = MARGIN + 34 + ci * ((inner_w - 68) // 2 + 10)
            draw.text((cx0, 916), lbl, font=_font(22, bold=True), fill=col)
            my = 960
            for m in items[:3]:
                txt = f"{m['tricode']}  {m['from_rank']}º → {m['to_rank']}º  ({m['conf']})"
                draw.text((cx0, my), _fit_line(draw, txt, _font(27, bold=True), (inner_w - 110) // 2), font=_font(27, bold=True), fill=INK)
                my += 72

    p5 = out_dir / "slide_05.jpg"
    _save_jpeg(img, p5)
    paths.append(p5)

    _write_manifest(out_dir, "balance", week_end, paths)
    return paths


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera carruseles 4:5 (JPEG) para daily, lupa y previa.")
    parser.add_argument("--slot", required=True, choices=("daily", "lupa", "previa", "historico", "balance"))
    parser.add_argument("--date", required=True, help="Fecha YYYY-MM-DD")
    args = parser.parse_args()

    if args.slot == "daily":
        paths = build_daily_carousel(args.date)
    elif args.slot == "lupa":
        paths = build_lupa_carousel(args.date)
    elif args.slot == "historico":
        paths = build_historico_carousel(args.date)
    elif args.slot == "balance":
        paths = build_balance_carousel(args.date)
    else:
        paths = build_previa_carousel(args.date)

    if paths:
        total_kb = sum(p.stat().st_size for p in paths) // 1024
        print(f"OK carrusel 4:5 ({args.slot}/{args.date}): {len(paths)} láminas ({total_kb} KB) -> {paths[0].parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
