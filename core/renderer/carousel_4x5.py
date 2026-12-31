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


def _is_cutout_rgba(img: Image.Image) -> bool:
    if img.mode != "RGBA":
        return False
    w, h = img.size
    if w < 10 or h < 10:
        return False
    alpha = img.getchannel("A")
    pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0)]
    return sum(1 for px, py in pts if alpha.getpixel((px, py)) < 200) >= 2


def _trim_cutout(img: Image.Image) -> Image.Image:
    if not _is_cutout_rgba(img):
        return img
    bbox = img.getchannel("A").getbbox()
    if bbox and (bbox[2] - bbox[0]) >= 40 and (bbox[3] - bbox[1]) >= 40:
        return img.crop(bbox)
    return img


def _load_portrait_safe(person_id: int, team: str = "", name: str = "") -> Image.Image | None:
    if not person_id and not name:
        return None
    try:
        from sports.nba.player_library import resolve_player_photo
        hit = resolve_player_photo(name=name, team=team, nba_person_id=person_id, allow_network=False)
        lp = hit.get("path")
        if lp and Path(lp).is_file():
            with Image.open(lp) as im:
                return _trim_cutout(im.convert("RGBA"))
    except Exception:
        pass
    if person_id:
        hs = Path("sports/nba/media/headshots") / f"{person_id}.png"
        if hs.is_file():
            try:
                with Image.open(hs) as im:
                    return _trim_cutout(im.convert("RGBA"))
            except Exception:
                pass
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

    portrait = _load_portrait_safe(
        int(data.get("person_id") or 0),
        team=str(data.get("team") or ""),
        name=str(data.get("player") or data.get("name") or ""),
    )
    hero_x = MARGIN
    if portrait is not None:
        box = (MARGIN, 368, MARGIN + 300, 748)
        _draw_shadow_card(draw1, box, radius=20, fill=CARD_BG)
        if _is_cutout_rgba(portrait):
            ratio = min(280 / max(1, portrait.width), 356 / max(1, portrait.height))
            nw = max(1, int(round(portrait.width * ratio)))
            nh = max(1, int(round(portrait.height * ratio)))
            resized = portrait.resize((nw, nh), RESAMPLE_LANCZOS)
            img1.paste(resized, (MARGIN + 4 + (292 - nw) // 2, 744 - nh), resized)
        else:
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


def _paste_portrait_box(
    img: Image.Image,
    draw: ImageDraw.ImageDraw,
    person_id: int,
    box: tuple[int, int, int, int],
    team: str = "",
    name: str = "",
) -> bool:
    portrait = _load_portrait_safe(person_id, team=team, name=name)
    if portrait is None:
        return False
    x0, y0, x1, y1 = box
    tw, th = x1 - x0, y1 - y0
    pw, ph = portrait.size
    if pw <= 0 or ph <= 0:
        return False
    if _is_cutout_rgba(portrait):
        card = Image.new("RGBA", (tw, th), (239, 233, 220, 255))
        scale = min((tw * 0.94) / pw, (th * 0.94) / ph)
        nw, nh = max(1, int(pw * scale)), max(1, int(ph * scale))
        resized = portrait.resize((nw, nh), RESAMPLE_LANCZOS)
        card.paste(resized, ((tw - nw) // 2, th - nh), resized)
        crop = card.convert("RGB")
    else:
        scale = max(tw / pw, th / ph)
        nw, nh = max(tw, int(pw * scale)), max(th, int(ph * scale))
        resized = portrait.resize((nw, nh), RESAMPLE_LANCZOS)
        ox = (nw - tw) // 2
        oy = min(max(0, int((nh - th) * 0.15)), max(0, nh - th))
        crop = resized.crop((ox, oy, ox + tw, oy + th)).convert("RGB")
    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw, th), radius=20, fill=255)
    img.paste(crop, (x0, y0), mask)
    draw.rounded_rectangle((x0, y0, x1, y1), radius=20, outline=LINE, width=2)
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
    has_pic = _paste_portrait_box(
        img,
        draw,
        int(hero.get("person_id") or 0),
        (W - MARGIN - 318, 232, W - MARGIN - 48, 560),
        team=str(hero.get("team") or ""),
        name=str(hero.get("name") or ""),
    )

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




MAPA_QUAD_COLORS = {
    "elite": "#B33A22",     # acento El Acta
    "polvora": "#B46B24",   # ocre tostado
    "cerrojo": "#2F5D4B",   # verde pino editorial
    "obras": "#6B655D",     # pizarra cálida
}

MAPA_QUAD_TINTS = {
    "elite": "#F4EAE3",
    "polvora": "#F5EFE6",
    "cerrojo": "#EAEFE9",
    "obras": "#EFEAE0",
}


def _fmt_es_num(val: Any, decimals: int = 1, signed: bool = False) -> str:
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


def draw_mapa_scatter(
    draw: ImageDraw.ImageDraw,
    data: dict[str, Any],
    box: tuple[int, int, int, int],
) -> None:
    """Dibuja el gráfico de dispersión Ataque (PF/PJ) vs Defensa (PC/PJ invertido) en Pillow puro."""
    x0, y0, x1, y1 = box
    teams = data.get("teams") or []
    avg_ppg = float(data.get("avg_ppg") or 115.0)
    if not teams:
        return

    pad_l, pad_r, pad_t, pad_b = 76, 32, 52, 74
    px0, py0 = x0 + pad_l, y0 + pad_t
    px1, py1 = x1 - pad_r, y1 - pad_b
    pw, ph = px1 - px0, py1 - py0

    pf_vals = [float(t["pf_pg"]) for t in teams]
    pa_vals = [float(t["pa_pg"]) for t in teams]
    x_min = min(pf_vals + [avg_ppg - 3.0]) - 1.4
    x_max = max(pf_vals + [avg_ppg + 3.0]) + 1.4
    y_min = min(pa_vals + [avg_ppg - 3.0]) - 1.4  # arriba (mejor defensa)
    y_max = max(pa_vals + [avg_ppg + 3.0]) + 1.4  # abajo (peor defensa)

    def sx(pf: float) -> float:
        return px0 + (pf - x_min) / max(0.1, x_max - x_min) * pw

    def sy(pa: float) -> float:
        return py0 + (pa - y_min) / max(0.1, y_max - y_min) * ph

    ax_x = sx(avg_ppg)
    ax_y = sy(avg_ppg)

    # Cuadrantes con tinte editorial sutil
    draw.rectangle((px0, py0, ax_x, ax_y), fill=MAPA_QUAD_TINTS["cerrojo"])
    draw.rectangle((ax_x, py0, px1, ax_y), fill=MAPA_QUAD_TINTS["elite"])
    draw.rectangle((px0, ax_y, ax_x, py1), fill=MAPA_QUAD_TINTS["obras"])
    draw.rectangle((ax_x, ax_y, px1, py1), fill=MAPA_QUAD_TINTS["polvora"])

    # Líneas de rejilla sutiles + marcas de eje
    tick_font = _font(18, bold=False, serif=False)
    for xv in range(int(x_min) + 1, int(x_max) + 1, 3):
        tx = sx(float(xv))
        if px0 + 18 <= tx <= px1 - 18:
            draw.line((tx, py0, tx, py1), fill="#DED7C8", width=1)
            lbl = str(xv)
            lw = _text_w(draw, lbl, tick_font)
            draw.text((tx - lw / 2, py1 + 8), lbl, font=tick_font, fill=MUTED)
    for yv in range(int(y_min) + 1, int(y_max) + 1, 3):
        ty = sy(float(yv))
        if py0 + 16 <= ty <= py1 - 16:
            draw.line((px0, ty, px1, ty), fill="#DED7C8", width=1)
            lbl = str(yv)
            lw = _text_w(draw, lbl, tick_font)
            draw.text((px0 - lw - 10, ty - 10), lbl, font=tick_font, fill=MUTED)

    # Ejes de media de la liga (línea discontinua)
    dash = 10
    cur_y = py0
    while cur_y < py1:
        draw.line((ax_x, cur_y, ax_x, min(py1, cur_y + dash)), fill="#8C8376", width=2)
        cur_y += dash * 1.8
    cur_x = px0
    while cur_x < px1:
        draw.line((cur_x, ax_y, min(px1, cur_x + dash), ax_y), fill="#8C8376", width=2)
        cur_x += dash * 1.8

    draw.rectangle((px0, py0, px1, py1), outline=LINE, width=2)

    # Títulos discretos en esquinas de cada cuadrante
    qf = _font(19, bold=True, serif=False)
    draw.text((px0 + 14, py0 + 10), "CERROJO", font=qf, fill="#2F5D4B")
    ew = _text_w(draw, "ÉLITE", qf)
    draw.text((px1 - ew - 14, py0 + 10), "ÉLITE", font=qf, fill="#B33A22")
    draw.text((px0 + 14, py1 - 30), "EN OBRAS", font=qf, fill="#6B655D")
    pw_lbl = _text_w(draw, "PÓLVORA", qf)
    draw.text((px1 - pw_lbl - 14, py1 - 30), "PÓLVORA", font=qf, fill="#9C5A1B")

    # Etiquetas de ejes
    af = _font(20, bold=True, serif=False)
    x_title = f"ATAQUE · PTS ANOTADOS / PJ   (media {_fmt_es_num(avg_ppg, 1)})  →"
    xw = _text_w(draw, x_title, af)
    draw.text((px0 + (pw - xw) / 2, py1 + 38), x_title, font=af, fill=INK)
    draw.text((px0, y0 + 12), "↑ MEJOR DEFENSA (menos PTS encajados / PJ)", font=af, fill=INK)

    # Posiciones reales de los 30 puntos + cajas iniciales de etiqueta
    lf = _font(19, bold=True, serif=False)
    nodes = []
    for t in teams:
        dx = sx(float(t["pf_pg"]))
        dy = sy(float(t["pa_pg"]))
        tri = str(t["tricode"])
        tw = _text_w(draw, tri, lf) + 6
        th = 22
        nodes.append({
            "tri": tri,
            "dx": dx,
            "dy": dy,
            "lx": dx,
            "ly": dy - 18,
            "w": tw,
            "h": th,
            "col": MAPA_QUAD_COLORS.get(t["quadrant"], MUTED),
        })

    # Resolvedor iterativo determinista (solo mueve etiquetas, nunca los puntos)
    for _ in range(70):
        for i in range(len(nodes)):
            ni = nodes[i]
            # Atracción suave hacia su punto
            ni["lx"] += (ni["dx"] - ni["lx"]) * 0.04
            ni["ly"] += ((ni["dy"] - 18) - ni["ly"]) * 0.04
            # Repulsión entre cajas de etiquetas
            for j in range(i + 1, len(nodes)):
                nj = nodes[j]
                ox = (ni["w"] + nj["w"]) / 2 + 4 - abs(ni["lx"] - nj["lx"])
                oy = (ni["h"] + nj["h"]) / 2 + 3 - abs(ni["ly"] - nj["ly"])
                if ox > 0 and oy > 0:
                    if ox < oy:
                        shift = (ox / 2) * (1 if ni["lx"] >= nj["lx"] else -1)
                        ni["lx"] += shift
                        nj["lx"] -= shift
                    else:
                        shift = (oy / 2) * (1 if ni["ly"] >= nj["ly"] else -1)
                        ni["ly"] += shift
                        nj["ly"] -= shift
            # Empuje leve fuera de otros puntos
            for j, nj in enumerate(nodes):
                vx = ni["lx"] - nj["dx"]
                vy = ni["ly"] - nj["dy"]
                if abs(vx) < ni["w"] / 2 + 8 and abs(vy) < ni["h"] / 2 + 8:
                    ni["ly"] += -2.2 if vy <= 0 else 2.2
            # Clamp dentro del área útil evitando títulos de esquina
            hw, hh = ni["w"] / 2, ni["h"] / 2
            ni["lx"] = min(max(ni["lx"], px0 + hw + 6), px1 - hw - 6)
            ni["ly"] = min(max(ni["ly"], py0 + hh + 34), py1 - hh - 34)

    # Líneas guía cuando la etiqueta se ha desplazado
    for n in nodes:
        dist = ((n["lx"] - n["dx"]) ** 2 + (n["ly"] - n["dy"]) ** 2) ** 0.5
        if dist > 20:
            draw.line((n["dx"], n["dy"], n["lx"], n["ly"]), fill="#B5AC9D", width=1)

    # Puntos exactos
    r = 8
    for n in nodes:
        draw.ellipse((n["dx"] - r - 2, n["dy"] - r - 2, n["dx"] + r + 2, n["dy"] + r + 2), fill=CARD_BG)
        draw.ellipse((n["dx"] - r, n["dy"] - r, n["dx"] + r, n["dy"] + r), fill=n["col"])

    # Etiquetas con halo fino crema para lectura nítida
    for n in nodes:
        tx = n["lx"] - _text_w(draw, n["tri"], lf) / 2
        ty = n["ly"] - 10
        draw.text((tx, ty), n["tri"], font=lf, fill=INK, stroke_width=3, stroke_fill=CARD_BG)


def build_mapa_carousel(target_date: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / "_mapa" / target_date
    json_path = slot_dir / "mapa.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"No existe {json_path} (ejecuta sports.nba.mapa_nba --date {target_date})")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    date_label = str(data.get("display_date_es") or _format_date_es(target_date))
    out_dir = slot_dir / "carousel"
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_carousel_dir(out_dir)

    total = 5
    paths: list[Path] = []
    inner_w = W - 2 * MARGIN

    # ---- Slide 1: Portada ----
    img, draw = _new_chrome("EL ACTA · EL MAPA NBA", date_label, 1, total)
    _draw_shadow_card(draw, (MARGIN, 180, W - MARGIN, 1210), radius=24, fill=CARD_BG)
    draw.rounded_rectangle((MARGIN, 180, W - MARGIN, 192), radius=4, fill=ACCENT)

    _draw_pill(draw, MARGIN + 48, 226, f"30 EQUIPOS · {data.get('min_gp', 0)}–{data.get('max_gp', 0)} PJ", bg=HIGHLIGHT_BG, fg=ACCENT, size=22)
    draw.text((MARGIN + 48, 294), "El Mapa", font=_font(78, bold=True, serif=True), fill=INK)
    draw.text((MARGIN + 48, 378), "de la NBA", font=_font(78, bold=True, serif=True), fill=ACCENT)
    draw.line((MARGIN + 48, 488, W - MARGIN - 48, 488), fill=LINE, width=2)

    qcounts = data.get("quadrant_counts") or {}
    qex = data.get("quadrant_examples") or {}
    quads = [
        ("cerrojo", "CERROJO", "Atacan menos · defienden mejor"),
        ("elite", "ÉLITE", "Atacan más · defienden mejor"),
        ("obras", "EN OBRAS", "Por debajo de la media en ambos"),
        ("polvora", "PÓLVORA", "Atacan más · encajan más"),
    ]
    qw = (inner_w - 96 - 24) // 2
    for idx_q, (qk, qtitle, qdesc) in enumerate(quads):
        col = idx_q % 2
        row = idx_q // 2
        qx0 = MARGIN + 48 + col * (qw + 24)
        qy0 = 516 + row * 184
        draw.rounded_rectangle((qx0, qy0, qx0 + qw, qy0 + 164), radius=18, fill=MAPA_QUAD_TINTS[qk], outline=LINE, width=2)
        draw.rounded_rectangle((qx0, qy0, qx0 + 10, qy0 + 164), radius=4, fill=MAPA_QUAD_COLORS[qk])
        draw.text((qx0 + 28, qy0 + 18), qtitle, font=_font(22, bold=True), fill=MAPA_QUAD_COLORS[qk])
        cnt_s = str(qcounts.get(qk, 0))
        cf = _font(56, bold=True, serif=True)
        cw = _text_w(draw, cnt_s, cf)
        draw.text((qx0 + qw - 26 - cw, qy0 + 12), cnt_s, font=cf, fill=INK)
        draw.text((qx0 + 28, qy0 + 78), _fit_line(draw, qdesc, _font(21), qw - 44), font=_font(21), fill=MUTED)
        ex_txt = " · ".join(qex.get(qk) or [])
        draw.text((qx0 + 28, qy0 + 116), _fit_line(draw, ex_txt, _font(23, bold=True), qw - 44), font=_font(23, bold=True), fill=INK)

    draw.rounded_rectangle((MARGIN + 48, 898, W - MARGIN - 48, 976), radius=16, fill=SOFT_BG, outline=LINE, width=1)
    media_txt = f"MEDIA LIGA: {_fmt_es_num(data.get('avg_ppg', 115.0), 1)} PTS ANOTADOS Y ENCAJADOS / PJ"
    mf = _font(23, bold=True)
    mw = _text_w(draw, media_txt, mf)
    draw.text((MARGIN + (inner_w - mw) / 2, 924), media_txt, font=mf, fill=INK)

    ny = 1010
    for ln in _wrap_lines(draw, str(data.get("note") or ""), _font(25), inner_w - 96, 4):
        draw.text((MARGIN + 48, ny), ln, font=_font(25), fill=MUTED)
        ny += 38

    p1 = out_dir / "slide_01.jpg"
    _save_jpeg(img, p1)
    paths.append(p1)

    # ---- Slide 2: Scatter plot de los 30 equipos ----
    img, draw = _new_chrome("EL ACTA · ATAQUE VS. DEFENSA", date_label, 2, total)
    draw.text((MARGIN, 178), "Los 30 equipos frente a la media", font=_font(44, bold=True, serif=True), fill=INK)
    _draw_shadow_card(draw, (MARGIN, 250, W - MARGIN, 1146), radius=24, fill=CARD_BG)
    draw_mapa_scatter(draw, data, (MARGIN + 10, 266, W - MARGIN - 10, 1130))

    draw.text((MARGIN, 1168), "Cada punto marca la cifra exacta del equipo; algunas etiquetas se separan con línea guía para evitar solapes.", font=_font(20), fill=MUTED)
    p2 = out_dir / "slide_02.jpg"
    _save_jpeg(img, p2)
    paths.append(p2)

    # ---- Slide 3: Victorias reales vs esperadas por margen ----
    img, draw = _new_chrome("EL ACTA · MARGEN REAL VS. ESPERADO", date_label, 3, total)
    draw.text((MARGIN, 180), "¿Qué equipos rinden distinto a su margen?", font=_font(40, bold=True, serif=True), fill=INK)
    draw.text((MARGIN, 236), "Comparativa entre victorias reales y victorias esperadas por puntos a favor y en contra.", font=_font(23), fill=MUTED)

    for ci, (label, items, col, bg_tint) in enumerate((
        ("POR ENCIMA DE SU MARGEN", data.get("overperformers") or [], "#2F5D4B", "#EAEFE9"),
        ("POR DEBAJO DE SU MARGEN", data.get("underperformers") or [], ACCENT, "#F4EAE3"),
    )):
        y_top = 294 + ci * 468
        _draw_shadow_card(draw, (MARGIN, y_top, W - MARGIN, y_top + 432), radius=20, fill=CARD_BG)
        draw.rounded_rectangle((MARGIN, y_top, W - MARGIN, y_top + 10), radius=4, fill=col)
        draw.text((MARGIN + 34, y_top + 28), label, font=_font(23, bold=True), fill=col)
        hdr_f = _font(20, bold=True)
        draw.text((W - MARGIN - 390, y_top + 32), "REAL", font=hdr_f, fill=MUTED)
        draw.text((W - MARGIN - 270, y_top + 32), "ESP.", font=hdr_f, fill=MUTED)
        draw.text((W - MARGIN - 140, y_top + 32), "DIF. V", font=hdr_f, fill=MUTED)

        ry = y_top + 76
        for t in items[:4]:
            draw.line((MARGIN + 32, ry, W - MARGIN - 32, ry), fill=LINE, width=1)
            draw.text((MARGIN + 36, ry + 22), f"{t['tricode']}  ·  {t['name']}", font=_font(30, bold=True), fill=INK)
            draw.text((MARGIN + 36, ry + 58), f"{t['conf']} · dif. {_fmt_es_num(t['diff'], 1, signed=True)} pts/PJ", font=_font(20), fill=MUTED)
            draw.text((W - MARGIN - 396, ry + 26), str(t["record"]), font=_font(29, bold=True), fill=INK)
            draw.text((W - MARGIN - 274, ry + 26), _fmt_es_num(t["exp_w"], 1), font=_font(29, bold=False), fill=MUTED)
            pill_txt = _fmt_es_num(t["luck"], 1, signed=True)
            _draw_pill(draw, W - MARGIN - 156, ry + 20, pill_txt, bg=bg_tint, fg=col, size=24, pad_x=18, pad_y=8)
            ry += 86

    p3 = out_dir / "slide_03.jpg"
    _save_jpeg(img, p3)
    paths.append(p3)

    # ---- Slide 4: Termómetro L10 y rachas ----
    img, draw = _new_chrome("EL ACTA · TERMÓMETRO NBA", date_label, 4, total)
    draw.text((MARGIN, 180), "Últimos 10 partidos y racha actual", font=_font(44, bold=True, serif=True), fill=INK)

    for ci, (label, items, col, bg_tint) in enumerate((
        ("MÁS CALIENTES", data.get("hot_teams") or [], "#2F5D4B", "#EAEFE9"),
        ("MÁS FRÍOS", data.get("cold_teams") or [], ACCENT, "#F4EAE3"),
    )):
        y_top = 264 + ci * 488
        _draw_shadow_card(draw, (MARGIN, y_top, W - MARGIN, y_top + 454), radius=20, fill=CARD_BG)
        draw.rounded_rectangle((MARGIN, y_top, W - MARGIN, y_top + 10), radius=4, fill=col)
        draw.text((MARGIN + 34, y_top + 26), label, font=_font(23, bold=True), fill=col)
        draw.text((W - MARGIN - 310, y_top + 30), "ÚLT. 10", font=_font(20, bold=True), fill=MUTED)
        draw.text((W - MARGIN - 140, y_top + 30), "RACHA", font=_font(20, bold=True), fill=MUTED)
        ry = y_top + 72
        for idx_t, t in enumerate(items[:5], 1):
            draw.line((MARGIN + 32, ry, W - MARGIN - 32, ry), fill=LINE, width=1)
            draw.text((MARGIN + 34, ry + 20), f"{idx_t}.", font=_font(26, bold=True, serif=True), fill=col if idx_t == 1 else MUTED)
            draw.text((MARGIN + 84, ry + 18), f"{t['tricode']}  ·  {t['name']} ({t['record']})", font=_font(28, bold=True), fill=INK)
            draw.text((W - MARGIN - 304, ry + 20), str(t["l10"]), font=_font(28, bold=True), fill=INK)
            _draw_pill(draw, W - MARGIN - 144, ry + 12, str(t["streak_es"]), bg=bg_tint, fg=col, size=22, pad_x=18, pad_y=8)
            ry += 74

    p4 = out_dir / "slide_04.jpg"
    _save_jpeg(img, p4)
    paths.append(p4)

    # ---- Slide 5: Este vs Oeste + top 3 ataques/defensas ----
    img, draw = _new_chrome("EL ACTA · ESTE VS. OESTE", date_label, 5, total)
    draw.text((MARGIN, 180), "El pulso entre conferencias", font=_font(44, bold=True, serif=True), fill=INK)

    confs = data.get("conferences") or {}
    col_gap = 28
    cw = (inner_w - col_gap) // 2
    for ci, (cname, accent_c) in enumerate((("Este", ACCENT), ("Oeste", "#2F5D4B"))):
        cd = confs.get(cname) or {}
        cx0 = MARGIN + ci * (cw + col_gap)
        _draw_shadow_card(draw, (cx0, 260, cx0 + cw, 670), radius=20, fill=CARD_BG)
        draw.rounded_rectangle((cx0, 260, cx0 + cw, 272), radius=4, fill=accent_c)
        draw.text((cx0 + 32, 294), cname.upper(), font=_font(28, bold=True), fill=accent_c)
        draw.text((cx0 + 32, 344), _fmt_es_num(cd.get("diff_pg", 0), 1, signed=True), font=_font(72, bold=True, serif=True), fill=INK)
        draw.text((cx0 + 32, 434), "diferencial medio (pts/PJ)", font=_font(21), fill=MUTED)
        draw.line((cx0 + 32, 478, cx0 + cw - 32, 478), fill=LINE, width=1)
        draw.text((cx0 + 32, 498), f"Ataque: {_fmt_es_num(cd.get('pf_pg', 0), 1)}   ·   Def.: {_fmt_es_num(cd.get('pa_pg', 0), 1)}", font=_font(23, bold=True), fill=INK)
        cq = cd.get("quadrants") or {}
        draw.text((cx0 + 32, 548), f"Élite: {cq.get('elite', 0)}  ·  Pólvora: {cq.get('polvora', 0)}", font=_font(22), fill=MUTED)
        draw.text((cx0 + 32, 588), f"Cerrojo: {cq.get('cerrojo', 0)}  ·  En obras: {cq.get('obras', 0)}", font=_font(22), fill=MUTED)

    for ci, (hdr, items, metric_key, accent_c) in enumerate((
        ("TOP 3 ATAQUES (PTS / PJ)", data.get("top_offense") or [], "pf_pg", ACCENT),
        ("TOP 3 DEFENSAS (ENCAJADOS / PJ)", data.get("top_defense") or [], "pa_pg", "#2F5D4B"),
    )):
        y_top = 716 + ci * 260
        _draw_shadow_card(draw, (MARGIN, y_top, W - MARGIN, y_top + 230), radius=20, fill=CARD_BG)
        draw.text((MARGIN + 34, y_top + 22), hdr, font=_font(22, bold=True), fill=accent_c)
        ry = y_top + 66
        for rk, t in enumerate(items[:3], 1):
            draw.line((MARGIN + 32, ry - 4, W - MARGIN - 32, ry - 4), fill=LINE, width=1)
            draw.text((MARGIN + 36, ry + 8), f"{rk}.  {t['tricode']} · {t['name']}", font=_font(29, bold=True), fill=INK)
            val_s = _fmt_es_num(t.get(metric_key, 0), 1)
            vf = _font(32, bold=True, serif=True)
            vw = _text_w(draw, val_s, vf)
            draw.text((W - MARGIN - 36 - vw, ry + 6), val_s, font=vf, fill=accent_c)
            ry += 52

    p5 = out_dir / "slide_05.jpg"
    _save_jpeg(img, p5)
    paths.append(p5)

    _write_manifest(out_dir, "mapa", target_date, paths)
    return paths





OFICIAL_COLORS = {
    "trade": ("#B33A22", "#F4EAE3"),
    "sign": ("#2F5D4B", "#EAEFE9"),
    "extend": ("#2F5D4B", "#EAEFE9"),
    "waive": ("#8C5218", "#F5EFE6"),
    "claim": ("#2F5D4B", "#EAEFE9"),
    "coach": ("#5B4B3E", "#F0ECE5"),
    "compound": ("#B33A22", "#F4EAE3"),
    "other": ("#6B655D", "#EFEAE0"),
}


def _load_rgba_fit(
    img_path: str,
    max_w: int,
    max_h: int,
    name: str = "",
    team: str = "",
    espn_id: Any = "",
    nba_id: Any = "",
) -> Image.Image | None:
    fp: Path | None = None
    if name or espn_id or nba_id:
        try:
            from sports.nba.player_library import resolve_player_photo
            hit = resolve_player_photo(
                name=name, team=team, espn_id=espn_id, nba_person_id=nba_id, allow_network=False
            )
            lp = Path(hit["path"]) if hit.get("path") else None
            if lp and lp.is_file():
                fp = lp
        except Exception:
            pass
    if fp is None and img_path:
        cand = Path(img_path)
        if cand.is_file():
            fp = cand
    if fp is None:
        return None
    try:
        with Image.open(fp) as im:
            rgba = im.convert("RGBA")
        # Recorte automático del espacio transparente sobrante
        bbox = rgba.getchannel("A").getbbox()
        if bbox:
            rgba = rgba.crop(bbox)
        pw, ph = rgba.size
        if pw <= 0 or ph <= 0:
            return None
        scale = min(max_w / pw, max_h / ph)
        nw, nh = max(1, int(pw * scale)), max(1, int(ph * scale))
        return rgba.resize((nw, nh), RESAMPLE_LANCZOS)
    except Exception:
        return None


def _short_side_summary(items: list[str]) -> str:
    if not items:
        return "Sin detalle adicional"
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} y {items[1]}"
    return f"{items[0]} + {len(items) - 1} más"


def build_oficial_carousel(bundle_id: str) -> list[Path]:
    """Genera 1 lámina 4:5 editorial por movimiento agrupadas en un único carrusel."""
    slot_dir = CONTENT_DIR / "nba" / "_oficial" / bundle_id
    json_path = slot_dir / "oficial.json"
    if not json_path.is_file():
        raise FileNotFoundError(f"No existe {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    events = data.get("events") or []
    if not events:
        raise ValueError(f"Sin eventos en {json_path}")

    date_label = str(data.get("display_date_es") or bundle_id[:10])
    out_dir = slot_dir / "carousel"
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_carousel_dir(out_dir)

    total = len(events)
    inner_w = W - 2 * MARGIN
    paths: list[Path] = []

    for idx, ev in enumerate(events, 1):
        hero = ev.get("hero_player") or (data.get("hero_player") if idx == 1 else {}) or {}
        col, tint = OFICIAL_COLORS.get(str(ev.get("kind") or "other"), ("#6B655D", "#EFEAE0"))
        ev_date_lbl = str(ev.get("display_date_es") or ev.get("tx_date") or date_label)
        hdr_date = date_label if total == 1 else f"{ev_date_lbl}  ·  {idx} / {total}"

        # Lienzo limpio (contador "i / N" solo si hay varios movimientos en la misma pasada)
        img = Image.new("RGB", (W, H), PAPER)
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, W, 10), fill=col)

        draw.text((MARGIN, 54), "EL ACTA", font=_font(30, bold=True, serif=True), fill=INK)
        sep_x = MARGIN + _text_w(draw, "EL ACTA", _font(30, bold=True, serif=True)) + 16
        draw.text((sep_x, 60), "·  OFICIAL NBA", font=_font(22, bold=True), fill=col)
        df = _font(24, bold=False)
        dw = _text_w(draw, hdr_date, df)
        draw.text((W - MARGIN - dw, 58), hdr_date, font=df, fill=MUTED)
        draw.line((MARGIN, 114, W - MARGIN, 114), fill=LINE, width=2)

        # Tarjeta principal
        c0, c1, r0, r1 = MARGIN, W - MARGIN, 152, 1216
        _draw_shadow_card(draw, (c0, r0, c1, r1), radius=28, fill=CARD_BG)
        draw.rounded_rectangle((c0, r0, c1, r0 + 12), radius=4, fill=col)

        badge_txt = f"{ev.get('badge_es', 'OFICIAL')} OFICIAL"
        _draw_pill(draw, c0 + 48, r0 + 42, badge_txt, bg=tint, fg=col, size=24, pad_x=22, pad_y=9)

        is_trade = ev.get("kind") == "trade" and bool(ev.get("other_team"))
        headshot_img = _load_rgba_fit(
            str(hero.get("headshot_file") or ""),
            max_w=720,
            max_h=485,
            name=str(hero.get("name") or ""),
            team=str(hero.get("team_dest") or ""),
            espn_id=hero.get("espn_id") or "",
            nba_id=hero.get("nba_person_id") or hero.get("person_id") or "",
        )

        # Encabezado de equipos
        y = r0 + 114
        if is_trade:
            matchup = f"{ev.get('team', '')}  ⇄  {ev.get('other_team', '')}"
            mf = _font(76, bold=True, serif=True)
            mw = _text_w(draw, matchup, mf)
            draw.text((c0 + (inner_w - mw) // 2, y), matchup, font=mf, fill=INK)
            y += 88
            sub_t = f"{ev.get('team_name', '')}  ·  {ev.get('other_team_name', '')}"
            sf = _font(24)
            sub_t = _fit_line(draw, sub_t, sf, inner_w - 96)
            sw = _text_w(draw, sub_t, sf)
            draw.text((c0 + (inner_w - sw) // 2, y), sub_t, font=sf, fill=MUTED)
            y += 48
        else:
            t_head = str(ev.get("team_name") or ev.get("team") or "")
            tf = _font(58, bold=True, serif=True)
            t_head = _fit_line(draw, t_head, tf, inner_w - 96)
            tw = _text_w(draw, t_head, tf)
            draw.text((c0 + (inner_w - tw) // 2, y + 6), t_head, font=tf, fill=INK)
            y += 96

        if headshot_img is not None:
            sx0, sy0, sx1, sy1 = c0 + 48, y + 12, c1 - 48, y + 518
            draw.rounded_rectangle((sx0, sy0, sx1, sy1), radius=24, fill=tint, outline=LINE, width=2)
            cx, cy = (sx0 + sx1) // 2, sy1 - 210
            rad = 210
            draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=CARD_BG)
            draw.ellipse((cx - rad - 16, cy - rad - 16, cx + rad + 16, cy + rad + 16), outline=col, width=2)

            hw, hh = headshot_img.size
            px = (sx0 + sx1 - hw) // 2
            py = sy1 - hh
            img.paste(headshot_img, (px, py), headshot_img)

            role_lbl = str(hero.get("role_label") or "").strip()
            if role_lbl:
                _draw_pill(draw, sx0 + 24, sy0 + 24, role_lbl, bg=CARD_BG, fg=col, size=22, pad_x=18, pad_y=8)

            ny = sy1 + 24
            p_name = _fit_line(draw, str(hero.get("name") or ""), _font(54, bold=True, serif=True), inner_w - 96)
            nw = _text_w(draw, p_name, _font(54, bold=True, serif=True))
            draw.text((c0 + (inner_w - nw) // 2, ny), p_name, font=_font(54, bold=True, serif=True), fill=INK)
            ny += 66

            stat_lbl = str((hero.get("stats") or {}).get("label_es") or "").strip()
            if stat_lbl:
                sf_stat = _font(25, bold=True)
                stw = _text_w(draw, stat_lbl, sf_stat)
                draw.text((c0 + (inner_w - stw) // 2, ny), stat_lbl, font=sf_stat, fill=col)
                ny += 42
            else:
                detail_es = next((str(a.get("detail_es") or "") for a in (ev.get("actions") or []) if a.get("detail_es")), "")
                if detail_es:
                    df_d = _font(25, bold=True)
                    dtw = _text_w(draw, detail_es, df_d)
                    draw.text((c0 + (inner_w - dtw) // 2, ny), detail_es, font=df_d, fill=col)
                    ny += 42

            draw.line((c0 + 64, ny + 8, c1 - 64, ny + 8), fill=LINE, width=2)
            ny += 28

            if is_trade:
                act0 = next((a for a in (ev.get("actions") or []) if a.get("kind") == "trade"), {})
                left_s = _short_side_summary(act0.get("in_assets") or [])
                right_s = _short_side_summary(act0.get("out_assets") or [])
                teaser = f"{act0.get('team', '')}: {left_s}   ·   {act0.get('other_team', '')}: {right_s}"
            else:
                teaser = str(ev.get("summary_es") or "")

            for ln in _wrap_lines(draw, teaser, _font(26, bold=False), inner_w - 112, 2):
                lw = _text_w(draw, ln, _font(26, bold=False))
                draw.text((c0 + (inner_w - lw) // 2, ny), ln, font=_font(26, bold=False), fill=INK)
                ny += 34
        else:
            ev_hl = str(ev.get("headline") or data.get("headline") or "")
            draw.rounded_rectangle((c0 + 48, y + 36, c1 - 48, y + 540), radius=24, fill=tint, outline=LINE, width=2)
            hl_lines = _wrap_lines(draw, ev_hl, _font(54, bold=True, serif=True), inner_w - 160, 3)
            ty = y + 120
            for ln in hl_lines:
                lw = _text_w(draw, ln, _font(54, bold=True, serif=True))
                draw.text((c0 + (inner_w - lw) // 2, ty), ln, font=_font(54, bold=True, serif=True), fill=INK)
                ty += 68
            draw.line((c0 + 180, ty + 20, c1 - 180, ty + 20), fill=col, width=3)
            ty += 52
            for ln in _wrap_lines(draw, str(ev.get("summary_es") or ""), _font(32), inner_w - 160, 4):
                lw = _text_w(draw, ln, _font(32))
                draw.text((c0 + (inner_w - lw) // 2, ty), ln, font=_font(32), fill=INK)
                ty += 44

        # Pie editorial limpio
        draw.line((c0 + 48, r1 - 92, c1 - 48, r1 - 92), fill=LINE, width=1)
        if total == 1:
            foot_top = "Detalles completos del movimiento en la descripción."
        elif idx == 1:
            foot_top = f"Desliza para ver los {total} movimientos · Detalle en la descripción."
        else:
            foot_top = f"Movimiento {idx} de {total} · Detalle completo en la descripción."
        draw.text((c0 + 48, r1 - 74), _fit_line(draw, foot_top, _font(23, bold=True), inner_w - 96), font=_font(23, bold=True), fill=col)
        src_line = f"Fuente: {ev.get('source_name', 'ESPN NBA Transactions')} · Sin rumores"
        draw.text((c0 + 48, r1 - 42), _fit_line(draw, src_line, _font(20), inner_w - 96), font=_font(20), fill=MUTED)

        p_slide = out_dir / f"slide_{idx:02d}.jpg"
        _save_jpeg(img, p_slide)
        paths.append(p_slide)

    _write_manifest(out_dir, "oficial", bundle_id, paths)
    return paths


def _pm_font(size: int, bold: bool = False, serif: bool = False) -> ImageFont.FreeTypeFont:
    fp = _resolve_font_path(bold=bold, serif=serif)
    return ImageFont.truetype(fp, size) if fp else ImageFont.load_default()

def _pm_fit(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> str:
    t = " ".join(str(text or "").split())
    if draw.textlength(t, font=font) <= max_w:
        return t
    while len(t) > 1 and draw.textlength(t + "…", font=font) > max_w:
        t = t[:-1].rstrip()
    return t + "…"

def _pm_wrap(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int, max_lines: int = 2) -> list[str]:
    words = " ".join(str(text or "").split()).split()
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
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _pm_fit(draw, lines[-1] + " …", font, max_w)
    return lines

def _pm_colors(status_key: str) -> tuple[str, str]:
    if status_key in ("out", "suspended"):
        return ("#B33A22", "#FFFFFF")
    if status_key in ("doubtful", "questionable", "day_to_day"):
        return ("#9A6316", "#FFFFFF")
    if status_key in ("probable", "returned"):
        return ("#2F5D4B", "#FFFFFF")
    return ("#5A554E", "#FFFFFF")

def _pm_pill(draw: ImageDraw.ImageDraw, x: int, y: int, text: str, bg: str, fg: str, font: Any, pad_x: int = 12, h: int = 28) -> int:
    tw = int(draw.textlength(text, font=font))
    w = tw + pad_x * 2
    draw.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg)
    draw.text((x + pad_x, y + (h - font.size) // 2 - 2), text, font=font, fill=fg)
    return w

def _pm_chrome(title_right: str, idx: int, total: int, footer_left: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    f_ey = _pm_font(20, bold=True)
    d.text((MARGIN, 46), "EL ACTA  ·  PARTE MÉDICO  ·  NBA", font=f_ey, fill=ACCENT)
    rt = _pm_fit(d, title_right, _pm_font(20), 340)
    d.text((W - MARGIN - d.textlength(rt, font=_pm_font(20)), 46), rt, font=_pm_font(20), fill=MUTED)
    d.line([(MARGIN, 88), (W - MARGIN, 88)], fill=LINE, width=2)
    d.line([(MARGIN, 1264), (W - MARGIN, 1264)], fill=LINE, width=2)
    d.text((MARGIN, 1282), footer_left, font=_pm_font(19), fill=MUTED)
    pg = f"{idx} / {total}"
    d.text((W - MARGIN - d.textlength(pg, font=_pm_font(20, bold=True)), 1281), pg, font=_pm_font(20, bold=True), fill=INK)
    return img, d

def _draw_parte_cover(data: dict[str, Any], total: int) -> Image.Image:
    dlabel = str(data.get("display_date_es") or data.get("date") or "")
    img, d = _pm_chrome(dlabel, 1, total, "Fuente: ESPN NBA Injuries (datos estructurados, sin especulación)")
    cnt = data.get("counts") or {}
    f_h = _pm_font(54, bold=True, serif=True)
    y = 112
    for ln in _pm_wrap(d, str(data.get("headline") or "Parte médico NBA"), f_h, W - 2 * MARGIN, 2):
        d.text((MARGIN, y), ln, font=f_h, fill=INK); y += 64
    f_n = _pm_font(23)
    for ln in _pm_wrap(d, str(data.get("note") or ""), f_n, W - 2 * MARGIN, 2):
        d.text((MARGIN, y + 6), ln, font=f_n, fill=MUTED); y += 32

    kpis = [("PARTIDOS", cnt.get("games", 0), INK), ("BAJAS", cnt.get("out", 0), ACCENT), ("SEGUIMIENTO", cnt.get("watch", 0), "#9A6316")]
    if cnt.get("returned", 0):
        kpis.append(("SALIDAS", cnt.get("returned", 0), "#2F5D4B"))
    gap = 20
    kw = (W - 2 * MARGIN - gap * (len(kpis) - 1)) // len(kpis)
    ky = 344
    for i, (lbl, val, col) in enumerate(kpis):
        x0 = MARGIN + i * (kw + gap)
        d.rounded_rectangle([x0, ky, x0 + kw, ky + 112], radius=16, fill=CARD_BG, outline=LINE, width=2)
        d.text((x0 + 22, ky + 16), lbl, font=_pm_font(17, bold=True), fill=MUTED)
        d.text((x0 + 22, ky + 42), str(val), font=_pm_font(52, bold=True, serif=True), fill=col)

    cx0, cy0, cx1, cy1 = MARGIN, 486, W - MARGIN, 1068
    d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=22, fill=CARD_BG, outline=LINE, width=2)
    hero = data.get("hero_player") or {}
    if hero.get("name"):
        d.text((cx0 + 36, cy0 + 34), "DESTACADO EN EL PARTE", font=_pm_font(19, bold=True), fill=MUTED)
        sbg, sfg = _pm_colors("out" if "BAJA" in str(hero.get("status_es")) or "SANCI" in str(hero.get("status_es")) else "day_to_day")
        pw = _pm_pill(d, cx0 + 36, cy0 + 72, str(hero.get("status_es") or "EN PARTE"), sbg, sfg, _pm_font(18, bold=True), 16, 36)
        dl = str(hero.get("delta_es") or "")
        if dl and dl not in ("SIGUE", "EN PARTE"):
            _pm_pill(d, cx0 + 48 + pw, cy0 + 72, dl, SOFT_BG, INK, _pm_font(17, bold=True), 14, 36)
        hy = cy0 + 132
        f_hn = _pm_font(52, bold=True, serif=True)
        for ln in _pm_wrap(d, str(hero["name"]), f_hn, 490, 2):
            d.text((cx0 + 36, hy), ln, font=f_hn, fill=INK); hy += 58
        d.text((cx0 + 36, hy + 8), str(hero.get("team") or ""), font=_pm_font(24, bold=True), fill=ACCENT)
        hy += 50
        for ln in _pm_wrap(d, str(hero.get("reason_es") or ""), _pm_font(28, bold=True), 490, 2):
            d.text((cx0 + 36, hy), ln, font=_pm_font(28, bold=True), fill=INK); hy += 36
        sl = str(((hero.get("stats") or {}).get("label_es")) or "")
        if sl:
            for ln in _pm_wrap(d, sl, _pm_font(21), 490, 2):
                d.text((cx0 + 36, hy + 18), ln, font=_pm_font(21), fill=MUTED); hy += 28
        hp = str(hero.get("headshot_file") or "")
        rgba = _load_rgba_fit(hp, 400, 520) if hp else None
        if rgba is not None:
            px = cx1 - 24 - rgba.width - (400 - rgba.width) // 2
            py = cy1 - rgba.height
            img.paste(rgba, (px, py), rgba)
        else:
            d.rounded_rectangle([cx1 - 360, cy0 + 96, cx1 - 48, cy1 - 96], radius=18, fill=SOFT_BG, outline=LINE, width=2)
            tri = str(hero.get("team") or "NBA")
            ft = _pm_font(92, bold=True, serif=True)
            d.text((cx1 - 204 - d.textlength(tri, font=ft) // 2, cy0 + 230), tri, font=ft, fill=ACCENT)
    else:
        d.text((cx0 + 40, cy0 + 260), "Sin novedades en el parte de hoy.", font=_pm_font(34, bold=True, serif=True), fill=INK)

    games = data.get("games") or []
    d.text((MARGIN, 1094), f"JORNADA · {len(games)} PARTIDOS", font=_pm_font(18, bold=True), fill=MUTED)
    px, py = MARGIN, 1130
    f_gp = _pm_font(19, bold=True)
    for g in games[:10]:
        lbl = f"{g['matchup']} · {g.get('tipoff_es', '').replace(' CET', '').replace(' CEST', '')}".rstrip(" ·")
        tw = int(d.textlength(lbl, font=f_gp)) + 26
        if px + tw > W - MARGIN:
            px, py = MARGIN, py + 44
        if py > 1210:
            break
        d.rounded_rectangle([px, py, px + tw, py + 36], radius=10, fill=SOFT_BG, outline=LINE, width=1)
        d.text((px + 13, py + 7), lbl, font=f_gp, fill=INK)
        px += tw + 12
    return img

def _draw_game_block(d: ImageDraw.ImageDraw, g: dict[str, Any], y0: int, h: int, compact: bool) -> None:
    d.rounded_rectangle([MARGIN, y0, W - MARGIN, y0 + h], radius=20, fill=CARD_BG, outline=LINE, width=2)
    hh = 68 if compact else 96
    d.rounded_rectangle([MARGIN, y0, W - MARGIN, y0 + hh], radius=20, fill=SOFT_BG)
    d.rectangle([MARGIN, y0 + hh - 20, W - MARGIN, y0 + hh], fill=SOFT_BG)
    d.line([(MARGIN, y0 + hh), (W - MARGIN, y0 + hh)], fill=LINE, width=2)
    fm = _pm_font(32 if compact else 42, bold=True, serif=True)
    d.text((MARGIN + 28, y0 + (14 if compact else 24)), str(g.get("matchup") or ""), font=fm, fill=INK)
    tip = str(g.get("tipoff_es") or "")
    ft = _pm_font(20 if compact else 24, bold=True)
    d.text((W - MARGIN - 28 - d.textlength(tip, font=ft), y0 + (22 if compact else 32)), tip, font=ft, fill=ACCENT)

    ai = g.get("away_injuries") or []
    hi = g.get("home_injuries") or []
    ret = g.get("returned") or []
    ret_h = 50 if (ret and not compact) else (38 if ret else 0)
    col_top = y0 + hh + 16
    col_bot = y0 + h - ret_h - 14
    mid = W // 2
    d.line([(mid, col_top), (mid, col_bot)], fill=LINE, width=1)
    row_h = 62 if compact else 78
    max_rows = max(1, (col_bot - col_top - 42) // row_h)
    f_ch = _pm_font(20 if compact else 23, bold=True)
    f_nm = _pm_font(20 if compact else 23, bold=True)
    f_rs = _pm_font(16 if compact else 18)
    f_pl = _pm_font(13 if compact else 15, bold=True)

    for cx, cw, label, plist in (
        (MARGIN + 24, mid - MARGIN - 40, f"{g.get('away_name', g.get('away', ''))} ({len(ai)})", ai),
        (mid + 20, W - MARGIN - mid - 44, f"{g.get('home_name', g.get('home', ''))} ({len(hi)})", hi),
    ):
        d.text((cx, col_top), _pm_fit(d, label, f_ch, cw), font=f_ch, fill=INK)
        ry = col_top + 38
        if not plist:
            d.text((cx, ry + 8), "Sin jugadores en el parte.", font=f_rs, fill=MUTED)
            continue
        show = plist[:max_rows]
        if len(plist) > max_rows:
            show = plist[: max_rows - 1]
        for pl in show:
            bg, fg = _pm_colors(str(pl.get("status_key") or ""))
            pw = _pm_pill(d, cx, ry, str(pl.get("status_es") or ""), bg, fg, f_pl, 9, 22 if compact else 25)
            dl = str(pl.get("delta_es") or "")
            if dl and dl not in ("SIGUE", "EN PARTE"):
                d_txt = _pm_fit(d, dl, f_pl, max(60, cw - pw - 10))
                d.text((cx + pw + 8, ry + 3), d_txt, font=f_pl, fill=ACCENT)
            ny = ry + (24 if compact else 28)
            d.text((cx, ny), _pm_fit(d, str(pl.get("name") or ""), f_nm, cw), font=f_nm, fill=INK)
            d.text((cx, ny + (21 if compact else 25)), _pm_fit(d, str(pl.get("reason_es") or ""), f_rs, cw), font=f_rs, fill=MUTED)
            ry += row_h
        if len(plist) > len(show):
            d.text((cx, ry + 6), f"+{len(plist) - len(show)} más en web y descripción", font=_pm_font(16, bold=True), fill=ACCENT)

    if ret:
        ry0 = y0 + h - ret_h
        d.line([(MARGIN + 20, ry0), (W - MARGIN - 20, ry0)], fill=LINE, width=1)
        names = ", ".join(f"{r['name']} ({r['team']})" for r in ret)
        d.text((MARGIN + 28, ry0 + (9 if compact else 14)), _pm_fit(d, f"SALEN DEL PARTE: {names}", _pm_font(17 if compact else 19, bold=True), W - 2 * MARGIN - 56), font=_pm_font(17 if compact else 19, bold=True), fill="#2F5D4B")

def build_parte_carousel(target_date: str) -> list[Path]:
    slot_dir = CONTENT_DIR / "nba" / "_parte" / target_date
    data = json.loads((slot_dir / "parte.json").read_text(encoding="utf-8"))
    games = data.get("games") or []
    per_slide = 1 if len(games) <= 8 else 2
    chunks = [games[i : i + per_slide] for i in range(0, len(games), per_slide)] if games else []
    total = 1 + len(chunks)
    out_dir = slot_dir / "carousel"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("slide_*.jpg"):
        old.unlink()

    slides: list[Path] = []
    p1 = out_dir / "slide_01.jpg"
    _save_jpeg(_draw_parte_cover(data, total), p1)
    slides.append(p1)

    dlabel = str(data.get("display_date_es") or target_date)
    for idx, ch in enumerate(chunks, 2):
        img, d = _pm_chrome(dlabel, idx, total, "El Acta · Parte médico oficial (sin rumores ni fechas fantasy)")
        if len(ch) == 1:
            _draw_game_block(d, ch[0], 122, 1106, compact=False)
        else:
            _draw_game_block(d, ch[0], 122, 536, compact=True)
            _draw_game_block(d, ch[1], 688, 536, compact=True)
        pn = out_dir / f"slide_{idx:02d}.jpg"
        _save_jpeg(img, pn)
        slides.append(pn)

    _write_manifest(out_dir, "parte", target_date, slides)
    return slides


def main() -> int:
    parser = argparse.ArgumentParser(description="Genera carruseles 4:5 (JPEG) para daily, lupa y previa.")
    parser.add_argument("--slot", required=True, choices=("daily", "lupa", "previa", "historico", "balance", "mapa", "oficial", "parte"))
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
    elif args.slot == "mapa":
        paths = build_mapa_carousel(args.date)
    elif args.slot == "oficial":
        paths = build_oficial_carousel(args.date)
    elif args.slot == "parte":
        paths = build_parte_carousel(args.date)
    else:
        paths = build_previa_carousel(args.date)

    if paths:
        total_kb = sum(p.stat().st_size for p in paths) // 1024
        print(f"OK carrusel 4:5 ({args.slot}/{args.date}): {len(paths)} láminas ({total_kb} KB) -> {paths[0].parent}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
