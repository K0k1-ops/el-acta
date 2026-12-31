from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from core.config import BRAND_NAME, get_theme

W, H = 1080, 1350
MARGIN = 56
FOOTER_Y = 1264


def _resolve_font_path(kind: str) -> str | None:
    k = (kind or "sans").lower().strip()
    is_bold = any(tok in k for tok in ("bold", "heavy", "black", "semi", "strong"))
    is_serif = "serif" in k or "editorial" in k or "georgia" in k
    is_mono = "mono" in k or "code" in k or "tabular" in k

    if is_mono:
        candidates = (
            [
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
                "/usr/share/fonts/truetype/ubuntu/UbuntuMono-B.ttf",
                "/System/Library/Fonts/Menlo.ttc",
            ]
            if is_bold
            else [
                "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
                "/usr/share/fonts/truetype/ubuntu/UbuntuMono-R.ttf",
                "/System/Library/Fonts/Menlo.ttc",
            ]
        )
    elif is_serif:
        candidates = (
            [
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
                "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
            ]
            if is_bold
            else [
                "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
                "/usr/share/fonts/truetype/noto/NotoSerif-Regular.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
                "/System/Library/Fonts/Supplemental/Georgia.ttf",
            ]
        )
    else:
        candidates = (
            [
                "/usr/share/fonts/truetype/inter/Inter-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
                "/usr/share/fonts/truetype/ubuntu/Ubuntu-B.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            ]
            if is_bold
            else [
                "/usr/share/fonts/truetype/inter/Inter-Regular.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                "/usr/share/fonts/truetype/ubuntu/Ubuntu-R.ttf",
                "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
            ]
        )

    for path in candidates:
        if Path(path).is_file():
            return path
    return None


_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (kind, max(8, int(size)))
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    path = _resolve_font_path(kind)
    f: ImageFont.FreeTypeFont | ImageFont.ImageFont
    if path:
        try:
            f = ImageFont.truetype(path, key[1])
        except OSError:
            f = ImageFont.load_default()
    else:
        f = ImageFont.load_default()
    _FONT_CACHE[key] = f
    return f


def _tw(draw: ImageDraw.ImageDraw, text: str, font: Any) -> float:
    txt = str(text or "")
    if not txt:
        return 0.0
    try:
        return float(draw.textlength(txt, font=font))
    except Exception:
        bbox = draw.textbbox((0, 0), txt, font=font)
        return float(bbox[2] - bbox[0])


def _fit(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: float) -> str:
    txt = str(text or "").strip()
    if not txt or _tw(draw, txt, font) <= max_w:
        return txt
    ell = "…"
    lo, hi = 0, len(txt)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _tw(draw, txt[:mid].rstrip() + ell, font) <= max_w:
            lo = mid
        else:
            hi = mid - 1
    return (txt[:lo].rstrip() + ell) if lo > 0 else ell


def _wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: Any,
    max_w: float,
    max_lines: int,
) -> list[str]:
    words = str(text or "").split()
    if not words or max_lines <= 0:
        return []
    lines: list[str] = []
    cur = words[0]
    for word in words[1:]:
        cand = f"{cur} {word}"
        if _tw(draw, cand, font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = word
            if len(lines) == max_lines - 1:
                break
    consumed = sum(len(ln.split()) for ln in lines)
    rest = " ".join(words[consumed:])
    if rest:
        lines.append(_fit(draw, rest, font, max_w))
    elif len(lines) < max_lines:
        lines.append(_fit(draw, cur, font, max_w))
    return lines[:max_lines]


def _shrink(
    draw: ImageDraw.ImageDraw,
    text: str,
    kind: str,
    start: int,
    min_size: int,
    max_w: float,
) -> Any:
    sz = int(start)
    while sz >= min_size:
        f = _font(kind, sz)
        if _tw(draw, text, f) <= max_w:
            return f
        sz -= 2
    return _font(kind, min_size)


def _pill(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    bg: str,
    fg: str,
    font: Any,
    px: int = 16,
    h: int = 38,
) -> float:
    txt = str(text or "")
    tw = _tw(draw, txt, font)
    pw = tw + px * 2
    draw.rounded_rectangle((x, y, x + pw, y + h), radius=h / 2, fill=bg)
    bbox = draw.textbbox((0, 0), txt, font=font)
    th = bbox[3] - bbox[1]
    ty = y + (h - th) / 2 - bbox[1]
    draw.text((x + px, ty), txt, font=font, fill=fg)
    return pw


def _safe_color(val: Any, fallback: str = "#4B525C") -> str:
    s = str(val or "").strip()
    if s.startswith("#") and len(s) in (4, 7):
        try:
            int(s[1:], 16)
            return s
        except ValueError:
            pass
    return fallback


def _short_surname(full_name: str) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    if not parts:
        return "—"
    if len(parts) == 1:
        return parts[0]
    if len(parts) >= 3 and parts[-2].lower() in ("de", "del", "van", "von", "la", "di"):
        return f"{parts[-2]} {parts[-1]}"
    return parts[-1]


def _fmt_pos(label: Any) -> str:
    txt = str(label if label is not None else "—").strip()
    if not txt or txt == "—":
        return "—"
    return f"P{txt}" if txt.isdigit() else txt


def _spanish_ids(event: dict[str, Any]) -> tuple[set[str], set[str]]:
    nums: set[str] = set()
    codes: set[str] = set()
    for sp in event.get("spanish_focus") or []:
        if sp.get("number"):
            nums.add(str(sp["number"]).strip())
        if sp.get("code"):
            codes.add(str(sp["code"]).upper().strip())
    return nums, codes


def _is_es(row: dict[str, Any], sp_nums: set[str], sp_codes: set[str]) -> bool:
    num = str(row.get("number") or "").strip()
    code = str(row.get("code") or "").upper().strip()
    return (bool(num) and num in sp_nums) or (bool(code) and code in sp_codes)


def _new_chrome(
    theme: dict[str, str],
    kicker: str,
    right_label: str,
    idx: int,
    total: int,
) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    paper = theme.get("paper", "#E6E8EB")
    accent = theme.get("accent", "#B81D24")
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    rule = theme.get("rule", "#C4C9D1")

    img = Image.new("RGB", (W, H), paper)
    draw = ImageDraw.Draw(img)

    draw.rectangle((0, 0, W, 10), fill=accent)

    fk = _font("sans_bold", 20)
    fr = _font("sans_bold", 19)
    draw.text((MARGIN, 36), _fit(draw, kicker.upper(), fk, 620), font=fk, fill=accent)
    rl_txt = _fit(draw, right_label, fr, 320)
    rw = _tw(draw, rl_txt, fr)
    draw.text((W - MARGIN - rw, 36), rl_txt, font=fr, fill=muted)
    draw.line((MARGIN, 76, W - MARGIN, 76), fill=ink, width=2)

    draw.line((MARGIN, FOOTER_Y, W - MARGIN, FOOTER_Y), fill=rule, width=2)
    fb = _font("serif_bold", 24)
    fm = _font("sans", 19)
    draw.text((MARGIN, FOOTER_Y + 20), BRAND_NAME, font=fb, fill=ink)
    cnt_txt = f"{idx} / {total}"
    cw = _tw(draw, cnt_txt, fm)
    draw.text((W - MARGIN - cw, FOOTER_Y + 24), cnt_txt, font=fm, fill=muted)
    sub_lbl = "Datos: Jolpica-F1 · OpenF1"
    sw = _tw(draw, sub_lbl, fm)
    draw.text(((W - sw) / 2, FOOTER_Y + 24), sub_lbl, font=fm, fill=muted)

    return img, draw


def _card(
    draw: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    theme: dict[str, str],
    radius: int = 16,
    fill: str | None = None,
    outline: str | None = None,
    width: int = 2,
) -> None:
    draw.rounded_rectangle(
        box,
        radius=radius,
        fill=fill or theme.get("card", "#F4F5F7"),
        outline=outline or theme.get("rule", "#C4C9D1"),
        width=width,
    )


def _draw_header_block(
    draw: ImageDraw.ImageDraw,
    theme: dict[str, str],
    title: str,
    subtitle: str = "",
    y: float = 104,
) -> float:
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    ft = _shrink(draw, title, "serif_bold", 48, 30, W - 2 * MARGIN)
    draw.text((MARGIN, y), _fit(draw, title, ft, W - 2 * MARGIN), font=ft, fill=ink)
    bbox = draw.textbbox((MARGIN, y), title, font=ft)
    next_y = bbox[3] + 10
    if subtitle:
        fs = _font("sans", 22)
        draw.text((MARGIN, next_y), _fit(draw, subtitle, fs, W - 2 * MARGIN), font=fs, fill=muted)
        sbox = draw.textbbox((MARGIN, next_y), subtitle, font=fs)
        next_y = sbox[3] + 16
    return next_y


def _render_cover_slide(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    date_lbl = str(event.get("date_label") or "")
    img, draw = _new_chrome(theme, kicker, date_lbl, idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    card_bg = theme.get("card", "#F4F5F7")
    surface = theme.get("surface", "#DCDFE4")

    y = 112.0
    gp_name = str(event.get("event_name") or event.get("circuit") or "Gran Premio")
    fp = _font("sans_bold", 20)
    blk_lbl = str(event.get("block_label") or event.get("block") or "Resumen").upper()
    pw_blk = _pill(draw, MARGIN, y, blk_lbl, ink, card_bg, fp, px=18, h=38)
    if event.get("is_sprint_weekend"):
        _pill(draw, MARGIN + pw_blk + 12, y, "SPRINT", accent, "#FFFFFF", fp, px=16, h=38)
    y += 58

    headline = str(event.get("headline") or gp_name)
    fh = _font("serif_bold", 54)
    for ln in _wrap(draw, headline, fh, W - 2 * MARGIN, max_lines=3):
        draw.text((MARGIN, y), ln, font=fh, fill=ink)
        y += 60

    sub = str(event.get("subtitle") or "")
    if sub:
        y += 8
        fs = _font("sans", 25)
        for ln in _wrap(draw, sub, fs, W - 2 * MARGIN, max_lines=2):
            draw.text((MARGIN, y), ln, font=fs, fill=muted)
            y += 32

    place = " · ".join(
        str(x) for x in (event.get("circuit"), event.get("locality"), event.get("country")) if x
    )
    if place:
        y += 10
        fp2 = _font("sans_bold", 20)
        draw.text((MARGIN, y), _fit(draw, place, fp2, W - 2 * MARGIN), font=fp2, fill=accent)
        y += 40

    y = max(y + 16, 445.0)
    block = str(event.get("block") or "")
    sessions = event.get("sessions") or []

    if block == "lupa" and event.get("lupa"):
        lp = event["lupa"]
        _card(draw, (MARGIN, y, W - MARGIN, y + 360), theme, radius=20, fill="#FFFFFF")
        fl = lp.get("fastest_lap")
        bg = (lp.get("biggest_gainers") or [None])[0]
        fs_stop = (lp.get("fastest_stops") or [None])[0]
        pit_lbl = str(lp.get("pit_metric_label") or "Parada en cajón (s)")
        cards_data = [
            ("VUELTA RÁPIDA", str(fl.get("time")) if fl else "—", f"{_short_surname(str(fl.get('name') or ''))} · v.{fl.get('lap')}" if fl else "Sin datos", ink),
            ("MAYOR REMONTADA", f"+{bg.get('gain')}" if bg else "—", f"{_short_surname(str(bg.get('name') or ''))} (P{bg.get('grid')} → P{bg.get('finish')})" if bg else "Sin datos", theme.get("positive", "#1B5E4A")),
            (pit_lbl.upper(), f"{float(fs_stop.get('duration_sec') or 0):.2f} s" if fs_stop else "—", f"{fs_stop.get('team')} · {fs_stop.get('code')}" if fs_stop else "Sin datos", accent),
        ]
        cw = (W - 2 * MARGIN - 48) / 3
        for i, (lbl, val, meta, col) in enumerate(cards_data):
            cx = MARGIN + 16 + i * (cw + 8)
            cy = y + 30
            draw.rounded_rectangle((cx, cy, cx + cw, y + 330), radius=14, fill=card_bg, outline=theme.get("rule", "#C4C9D1"), width=1)
            draw.rectangle((cx, cy, cx + cw, cy + 7), fill=col)
            flbl = _font("sans_bold", 16)
            fval = _shrink(draw, val, "mono_bold", 42, 28, cw - 32)
            fmeta = _font("sans", 19)
            draw.text((cx + 16, cy + 32), _fit(draw, lbl, flbl, cw - 32), font=flbl, fill=muted)
            draw.text((cx + 16, cy + 108), _fit(draw, val, fval, cw - 32), font=fval, fill=col)
            for li, ln in enumerate(_wrap(draw, meta, fmeta, cw - 32, max_lines=2)):
                draw.text((cx + 16, cy + 190 + li * 26), ln, font=fmeta, fill=ink)
        y += 384
    else:
        primary = next((s for s in sessions if s.get("code") in ("RACE", "Q", "SPR")), None) or (sessions[-1] if sessions else None)
        results = (primary.get("results") or []) if primary else []
        top3 = results[:3]
        if top3:
            _card(draw, (MARGIN, y, W - MARGIN, y + 400), theme, radius=20, fill="#FFFFFF")
            fsec = _font("sans_bold", 19)
            lbl_top = f"TOP 3 · {str(primary.get('label_es') or '').upper()}  ({len(results)} PILOTOS)"
            draw.text((MARGIN + 26, y + 22), _fit(draw, lbl_top, fsec, W - 2 * MARGIN - 52), font=fsec, fill=muted)
            row_y = y + 66
            for r in top3:
                tc = _safe_color(r.get("team_color"))
                rh = 96
                draw.rounded_rectangle((MARGIN + 24, row_y, W - MARGIN - 24, row_y + rh), radius=12, fill=card_bg)
                draw.rectangle((MARGIN + 24, row_y, MARGIN + 34, row_y + rh), fill=tc)
                fpos = _font("mono_bold", 34)
                fnm = _font("serif_bold", 31)
                ftm = _font("sans", 20)
                fval = _font("mono_bold", 26)
                draw.text((MARGIN + 52, row_y + 26), _fmt_pos(r.get("position_label")), font=fpos, fill=accent if r.get("position") == 1 else ink)
                val_txt = str(r.get("time_display") or r.get("gap_display") or "—")
                vw = _tw(draw, val_txt, fval)
                draw.text((W - MARGIN - 44 - vw, row_y + 30), val_txt, font=fval, fill=ink)
                name_max = W - 2 * MARGIN - 240 - vw
                draw.text((MARGIN + 152, row_y + 16), _fit(draw, str(r.get("name") or ""), fnm, name_max), font=fnm, fill=ink)
                draw.text((MARGIN + 152, row_y + 56), _fit(draw, f"{r.get('team')} · #{r.get('number')}", ftm, name_max), font=ftm, fill=muted)
                row_y += rh + 12
            y += 424
        else:
            note = str(event.get("context_note") or "Aún no hay resultados publicados para este bloque.")
            _card(draw, (MARGIN, y, W - MARGIN, y + 200), theme, radius=18, fill=surface)
            fn = _font("sans", 26)
            ny = y + 36
            for ln in _wrap(draw, note, fn, W - 2 * MARGIN - 60, max_lines=4):
                draw.text((MARGIN + 30, ny), ln, font=fn, fill=ink)
                ny += 36
            y += 224

    focus = event.get("spanish_focus") or []
    if focus and y + 176 <= FOOTER_Y - 24:
        _card(draw, (MARGIN, y, W - MARGIN, y + 176), theme, radius=16, fill=surface)
        fs_h = _font("sans_bold", 17)
        draw.text((MARGIN + 24, y + 18), "SEGUIMIENTO ESPAÑOL", font=fs_h, fill=accent)
        n_sp = max(1, min(len(focus), 2))
        cw = (W - 2 * MARGIN - 48 - (n_sp - 1) * 16) / n_sp
        for i, sp in enumerate(focus[:2]):
            cx = MARGIN + 24 + i * (cw + 16)
            entries = sp.get("entries") or []
            last_e = entries[-1] if entries else None
            tc = _safe_color(last_e.get("team_color") if last_e else None)
            draw.rounded_rectangle((cx, y + 52, cx + cw, y + 152), radius=12, fill="#FFFFFF")
            draw.rectangle((cx, y + 52, cx + 8, y + 152), fill=tc)
            fn = _font("sans_bold", 23)
            fm = _font("mono_bold", 21)
            draw.text((cx + 22, y + 66), _fit(draw, str(sp.get("name") or ""), fn, cw - 36), font=fn, fill=ink)
            if last_e:
                st_txt = f"{last_e.get('session_label') or last_e.get('session_code')}: {_fmt_pos(last_e.get('position_label'))}"
            else:
                st_txt = "Sin datos en este bloque"
            draw.text((cx + 22, y + 104), _fit(draw, st_txt, fm, cw - 36), font=fm, fill=muted)

    return img


def _render_starting_grid_slide(
    event: dict[str, Any],
    session: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
    mode: str = "qualy",
) -> Image.Image:
    """Lámina única con TODOS los pilotos en parrilla de salida escalonada (estilo asfalto)."""
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    right_lbl = "PARRILLA DE SALIDA" if mode == "race_grid" else "PARRILLA PROVISIONAL"
    img, draw = _new_chrome(theme, kicker, right_lbl, idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    pos_col = theme.get("positive", "#1B5E4A")

    results = list(session.get("results") or [])
    sp_nums, sp_codes = _spanish_ids(event)

    placed: list[dict[str, Any]] = []
    tail: list[dict[str, Any]] = []
    if mode == "race_grid":
        for r in results:
            g = r.get("grid")
            if isinstance(g, int) and g > 0:
                placed.append(r)
            else:
                tail.append(r)
        placed.sort(key=lambda r: int(r["grid"]))
        title = f"Parrilla de salida ({len(results)} pilotos)"
        subtitle = "Orden real de salida del GP · impares izquierda, pares escalonados derecha"
    else:
        for r in results:
            p = r.get("position")
            if isinstance(p, int) and p > 0:
                placed.append(r)
            else:
                tail.append(r)
        placed.sort(key=lambda r: int(r["position"]))
        title = f"Parrilla provisional ({len(results)} pilotos)"
        subtitle = "Resultado de clasificación · antes de posibles sanciones"

    y_after = _draw_header_block(draw, theme, title, subtitle, y=96)

    track_top = y_after + 6
    track_bot = FOOTER_Y - 20
    draw.rounded_rectangle(
        (MARGIN, track_top, W - MARGIN, track_bot),
        radius=20,
        fill="#CDD2DA",
        outline="#B1B8C2",
        width=2,
    )

    line_y = track_top + 18
    line_h = 18
    fmk = _font("mono_bold", 15)
    pole_pw = _pill(draw, MARGIN + 20, line_y - 4, "POLE", "#FFFFFF", accent, fmk, px=12, h=26)
    sal_txt = "SALIDA"
    sal_tw = _tw(draw, sal_txt, fmk)
    sal_pw = sal_tw + 40
    sal_x = W - MARGIN - 20 - sal_pw
    draw.rounded_rectangle((sal_x, line_y - 4, sal_x + sal_pw, line_y + 22), radius=13, fill="#FFFFFF")
    sbbox = draw.textbbox((0, 0), sal_txt, font=fmk)
    sty = (line_y - 4) + (26 - (sbbox[3] - sbbox[1])) / 2 - sbbox[1]
    draw.text((sal_x + 12, sty), sal_txt, font=fmk, fill=ink)
    ax = sal_x + 12 + sal_tw + 12
    ay = line_y + 9
    draw.polygon([(ax, ay - 6), (ax - 5, ay + 4), (ax + 5, ay + 4)], fill=accent)

    check_x0 = MARGIN + 20 + pole_pw + 12
    check_x1 = sal_x - 12
    sq = 9
    cx = check_x0
    col_i = 0
    while cx < check_x1:
        w_sq = min(sq, check_x1 - cx)
        c0 = "#14161A" if col_i % 2 == 0 else "#FFFFFF"
        c1 = "#FFFFFF" if col_i % 2 == 0 else "#14161A"
        draw.rectangle((cx, line_y, cx + w_sq, line_y + 9), fill=c0)
        draw.rectangle((cx, line_y + 9, cx + w_sq, line_y + line_h), fill=c1)
        cx += sq
        col_i += 1

    tail_h = 46 if tail else 0
    grid_top = line_y + line_h + 18
    grid_bot = track_bot - 18 - tail_h
    n_placed = len(placed)
    rows = max(1, math.ceil(n_placed / 2))
    stagger = 24 if rows <= 11 else 18
    row_gap = 9 if rows <= 11 else 7
    center_gap = 40
    track_inner_l = MARGIN + 20
    track_inner_r = W - MARGIN - 20
    slot_w = (track_inner_r - track_inner_l - center_gap) / 2
    avail_h = grid_bot - grid_top
    slot_h = max(56.0, (avail_h - stagger - row_gap * (rows - 1)) / rows)

    mid_x = W / 2
    dy = grid_top
    while dy < grid_bot - 6:
        draw.line((mid_x, dy, mid_x, min(grid_bot, dy + 16)), fill="#EAECEF", width=2)
        dy += 28

    f_pos = _font("mono_bold", 18 if slot_h >= 72 else 16)
    f_name = _font("sans_bold", 21 if slot_h >= 78 else (19 if slot_h >= 68 else 17))
    f_team = _font("sans", 15 if slot_h >= 74 else 13)
    f_metric = _font("mono_bold", 16 if slot_h >= 74 else 14)
    f_es = _font("sans_bold", 12)

    for i, r in enumerate(placed):
        col = i % 2
        row = i // 2
        sx = track_inner_l if col == 0 else (mid_x + center_gap / 2)
        sy = grid_top + row * (slot_h + row_gap) + (stagger if col == 1 else 0)
        ex = sx + slot_w
        ey = sy + slot_h

        bw = 3
        bcol = "#FFFFFF"
        draw.line((sx, sy, ex, sy), fill=bcol, width=bw)
        draw.line((sx, sy, sx, ey - 10), fill=bcol, width=bw)
        draw.line((ex, sy, ex, ey - 10), fill=bcol, width=bw)

        ix0, iy0, ix1, iy1 = sx + 6, sy + 6, ex - 6, ey - 2
        is_pole = (i == 0)
        is_spanish = _is_es(r, sp_nums, sp_codes)
        fill_c = "#FFFFFF" if is_pole else "#F4F5F7"
        out_c = accent if is_spanish else "#B5BCC6"
        out_w = 3 if is_spanish else 1
        draw.rounded_rectangle((ix0, iy0, ix1, iy1), radius=7, fill=fill_c, outline=out_c, width=out_w)

        tc = _safe_color(r.get("team_color"))
        draw.rounded_rectangle((ix0 + 1, iy0 + 1, ix0 + 9, iy1 - 1), radius=3, fill=tc)

        grid_pos = int(r["grid"]) if mode == "race_grid" else int(r["position"])
        draw.text((ix0 + 18, iy0 + 6), f"P{grid_pos}", font=f_pos, fill=accent if is_pole else ink)

        surname = _short_surname(str(r.get("name") or r.get("code") or ""))
        name_x = ix0 + 68
        name_max = (ix1 - ix0) - 140 if is_spanish else (ix1 - ix0) - 96
        if mode == "race_grid":
            fin_txt = _fmt_pos(r.get("position_label"))
            gain = r.get("gain")
            if not r.get("is_classified", True):
                met_txt = str(r.get("status_display") or fin_txt)
                met_col = accent
            elif isinstance(gain, int) and gain > 0:
                met_txt = f"Meta {fin_txt} (+{gain})"
                met_col = pos_col
            elif isinstance(gain, int) and gain < 0:
                met_txt = f"Meta {fin_txt} ({gain})"
                met_col = accent
            else:
                met_txt = f"Meta {fin_txt}"
                met_col = ink
        else:
            met_txt = str(r.get("time_display") or "—")
            met_col = ink

        fit_name = _fit(draw, surname, f_name, name_max)
        draw.text((name_x, iy0 + 5), fit_name, font=f_name, fill=ink)
        if is_spanish:
            nw = _tw(draw, fit_name, f_name)
            px_es = min(ix1 - 40, name_x + nw + 8)
            draw.rounded_rectangle((px_es, iy0 + 8, px_es + 30, iy0 + 26), radius=4, fill=accent)
            draw.text((px_es + 6, iy0 + 10), "ES", font=f_es, fill="#FFFFFF")

        bot_y = iy1 - (22 if slot_h >= 72 else 19)
        mw = _tw(draw, met_txt, f_metric)
        draw.text((ix1 - 12 - mw, bot_y), met_txt, font=f_metric, fill=met_col)
        team_max = (ix1 - ix0) - 34 - mw
        draw.text((ix0 + 18, bot_y + 1), _fit(draw, str(r.get("team") or ""), f_team, max(60, team_max)), font=f_team, fill=muted)

    if tail:
        ty = track_bot - tail_h + 6
        draw.line((track_inner_l, ty - 4, track_inner_r, ty - 4), fill="#FFFFFF", width=2)
        ft_lbl = _font("sans_bold", 15)
        tail_prefix = "PIT LANE: " if mode == "race_grid" else "SIN TIEMPO / NC: "
        tail_str = tail_prefix + " · ".join(
            f"{_short_surname(str(r.get('name') or r.get('code') or ''))} ({r.get('code')})" for r in tail
        )
        draw.text((track_inner_l, ty + 6), _fit(draw, tail_str, ft_lbl, track_inner_r - track_inner_l), font=ft_lbl, fill=ink)

    return img


def _render_session_chunk_slide(
    event: dict[str, Any],
    session: dict[str, Any],
    rows: list[dict[str, Any]],
    chunk_label: str,
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    code = str(session.get("code") or "")
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    right_lbl = f"{str(session.get('label_es') or code).upper()} · {chunk_label}"
    img, draw = _new_chrome(theme, kicker, right_lbl, idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    pos_col = theme.get("positive", "#1B5E4A")
    surface = theme.get("surface", "#DCDFE4")

    all_n = len(session.get("results") or [])
    subtitle = f"{all_n} pilotos · {chunk_label} · {session.get('date_es') or ''}".strip(" ·")
    y_after = _draw_header_block(draw, theme, str(session.get("label_es") or "Resultados"), subtitle, y=102)

    is_race = code in ("RACE", "SPR")
    is_qualy = code == "Q"
    sp_nums, sp_codes = _spanish_ids(event)

    card_top = y_after + 6
    n_rows = max(1, len(rows))
    hdr_h = 52
    avail_row_h = (FOOTER_Y - 26) - (card_top + hdr_h)
    row_h = min(78.0, avail_row_h / n_rows)
    card_bot = card_top + hdr_h + row_h * n_rows
    _card(draw, (MARGIN, card_top, W - MARGIN, card_bot), theme, radius=18, fill="#FFFFFF")

    fh = _font("sans_bold", 16)
    draw.text((MARGIN + 22, card_top + 17), "POS", font=fh, fill=muted)
    draw.text((MARGIN + 114, card_top + 17), "PILOTO / EQUIPO", font=fh, fill=muted)
    if is_race:
        draw.text((W - MARGIN - 270, card_top + 17), "TIEMPO / ESTADO", font=fh, fill=muted)
        pw_hdr = _tw(draw, "PTS", fh)
        draw.text((W - MARGIN - 26 - pw_hdr, card_top + 17), "PTS", font=fh, fill=muted)
    elif is_qualy:
        draw.text((W - MARGIN - 280, card_top + 17), "FASE", font=fh, fill=muted)
        mw_hdr = _tw(draw, "MEJOR TIEMPO", fh)
        draw.text((W - MARGIN - 26 - mw_hdr, card_top + 17), "MEJOR TIEMPO", font=fh, fill=muted)
    else:
        mw_hdr = _tw(draw, "MEJOR / DIF.", fh)
        draw.text((W - MARGIN - 26 - mw_hdr, card_top + 17), "MEJOR / DIF.", font=fh, fill=muted)

    draw.line((MARGIN + 16, card_top + hdr_h, W - MARGIN - 16, card_top + hdr_h), fill=theme.get("rule", "#C4C9D1"), width=2)

    f_pos = _font("mono_bold", 24 if row_h >= 66 else 21)
    f_gain = _font("mono_bold", 16)
    f_name = _font("sans_bold", 24 if row_h >= 66 else 21)
    f_team = _font("sans", 17 if row_h >= 66 else 15)
    f_val = _font("mono_bold", 22 if row_h >= 66 else 19)
    f_pts = _font("mono_bold", 24 if row_h >= 66 else 21)
    f_es = _font("sans_bold", 12)

    for i, r in enumerate(rows):
        ry = card_top + hdr_h + i * row_h
        is_spanish = _is_es(r, sp_nums, sp_codes)
        if is_spanish:
            draw.rectangle((MARGIN + 2, ry + 1, W - MARGIN - 2, ry + row_h - 1), fill="#F8ECEC")
        elif i % 2 == 1:
            draw.rectangle((MARGIN + 2, ry + 1, W - MARGIN - 2, ry + row_h - 1), fill=theme.get("card", "#F4F5F7"))

        if i > 0:
            draw.line((MARGIN + 16, ry, W - MARGIN - 16, ry), fill=surface, width=1)

        tc = _safe_color(r.get("team_color"))
        draw.rectangle((MARGIN + 10, ry + 8, MARGIN + 18, ry + row_h - 8), fill=tc)

        pos_lbl = str(r.get("position_label") or "—")
        is_dnf = not pos_lbl.isdigit()
        draw.text((MARGIN + 28, ry + (row_h - 28) / 2), pos_lbl, font=f_pos, fill=accent if is_dnf else ink)

        if is_race and isinstance(r.get("gain"), int) and r["gain"] != 0:
            g = r["gain"]
            g_txt = f"+{g}" if g > 0 else str(g)
            draw.text((MARGIN + 64, ry + (row_h - 18) / 2 + 2), g_txt, font=f_gain, fill=pos_col if g > 0 else accent)

        name_txt = str(r.get("name") or r.get("code") or "—")
        name_max = 460 if not is_spanish else 415
        fit_nm = _fit(draw, name_txt, f_name, name_max)
        ny = ry + (row_h * 0.16)
        draw.text((MARGIN + 114, ny), fit_nm, font=f_name, fill=ink)
        if is_spanish:
            nw = _tw(draw, fit_nm, f_name)
            px = MARGIN + 114 + nw + 8
            draw.rounded_rectangle((px, ny + 4, px + 32, ny + 22), radius=4, fill=accent)
            draw.text((px + 7, ny + 6), "ES", font=f_es, fill="#FFFFFF")

        sub_meta = f"{r.get('team')} · {r.get('code')}"
        if is_race and r.get("grid"):
            sub_meta += f" · sal. P{r.get('grid')}"
        elif is_race and r.get("grid") == 0:
            sub_meta += " · pit lane"
        if is_race and r.get("fastest_lap_rank") == 1:
            sub_meta += " · VR"
        draw.text((MARGIN + 114, ry + row_h * 0.56), _fit(draw, sub_meta, f_team, 480), font=f_team, fill=muted)

        if is_race:
            t_txt = str(r.get("time_display") or r.get("status_display") or "—")
            pts_txt = str(r.get("points") or "0")
            draw.text((W - MARGIN - 270, ry + (row_h - 24) / 2), _fit(draw, t_txt, f_val, 190), font=f_val, fill=ink if r.get("is_classified", True) else accent)
            pw = _tw(draw, pts_txt, f_pts)
            draw.text((W - MARGIN - 26 - pw, ry + (row_h - 26) / 2), pts_txt, font=f_pts, fill=ink if pts_txt != "0" else muted)
        elif is_qualy:
            phase_txt = str(r.get("status_display") or "—")
            draw.text((W - MARGIN - 280, ry + (row_h - 24) / 2), _fit(draw, phase_txt, f_team, 90), font=f_team, fill=muted)
            t_txt = str(r.get("time_display") or "—")
            tw_t = _tw(draw, t_txt, f_val)
            draw.text((W - MARGIN - 26 - tw_t, ry + (row_h - 24) / 2), t_txt, font=f_val, fill=ink)
        else:
            t_txt = str(r.get("time_display") or r.get("gap_display") or "—")
            tw_t = _tw(draw, t_txt, f_val)
            draw.text((W - MARGIN - 26 - tw_t, ry + (row_h - 24) / 2), t_txt, font=f_val, fill=ink)

    return img


def _render_standings_slide(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    standings = event.get("standings") or {}
    drivers = list(standings.get("drivers") or [])
    constructors = list(standings.get("constructors") or [])
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    img, draw = _new_chrome(theme, kicker, "MUNDIALES COMPLETOS", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    rule = theme.get("rule", "#C4C9D1")
    sp_nums, sp_codes = _spanish_ids(event)

    y_after = _draw_header_block(
        draw,
        theme,
        "Mundiales tras el GP",
        f"Pilotos ({len(drivers)}) · Constructores ({len(constructors)})",
        y=102,
    )

    d_rows = max(1, math.ceil(len(drivers) / 2))
    d_top = y_after + 6
    d_hdr = 48
    d_rh = min(49.0, max(36.0, 560.0 / d_rows))
    d_bot = d_top + d_hdr + d_rows * d_rh + 10
    _card(draw, (MARGIN, d_top, W - MARGIN, d_bot), theme, radius=16, fill="#FFFFFF")
    fs_h = _font("sans_bold", 17)
    draw.text((MARGIN + 22, d_top + 14), f"PILOTOS ({len(drivers)})", font=fs_h, fill=muted)
    draw.line((MARGIN + 16, d_top + d_hdr - 4, W - MARGIN - 16, d_top + d_hdr - 4), fill=rule, width=2)

    col_w = (W - 2 * MARGIN - 48) / 2
    f_dp = _font("mono_bold", 18)
    f_dn = _font("sans_bold", 19)
    f_dpts = _font("mono_bold", 19)
    for i, d in enumerate(drivers):
        col = 0 if i < d_rows else 1
        row = i if col == 0 else (i - d_rows)
        cx = MARGIN + 18 + col * (col_w + 12)
        ry = d_top + d_hdr + row * d_rh
        if _is_es(d, sp_nums, sp_codes):
            draw.rounded_rectangle((cx, ry + 2, cx + col_w - 6, ry + d_rh - 2), radius=6, fill="#F8ECEC")
        tc = _safe_color(d.get("team_color"))
        draw.rectangle((cx + 6, ry + 8, cx + 12, ry + d_rh - 8), fill=tc)
        draw.text((cx + 20, ry + (d_rh - 20) / 2), str(d.get("position") or "—"), font=f_dp, fill=muted)
        pts = str(d.get("points") or "0")
        pw = _tw(draw, pts, f_dpts)
        draw.text((cx + col_w - 18 - pw, ry + (d_rh - 20) / 2), pts, font=f_dpts, fill=ink)
        nm = _short_surname(str(d.get("name") or d.get("code") or ""))
        draw.text((cx + 62, ry + (d_rh - 20) / 2), _fit(draw, f"{nm} ({d.get('code')})", f_dn, col_w - 92 - pw), font=f_dn, fill=ink)

    c_rows = max(1, math.ceil(len(constructors) / 2))
    c_top = d_bot + 22
    c_hdr = 48
    c_rh = min(48.0, max(36.0, (FOOTER_Y - 24 - c_top - c_hdr - 10) / c_rows))
    c_bot = c_top + c_hdr + c_rows * c_rh + 10
    _card(draw, (MARGIN, c_top, W - MARGIN, c_bot), theme, radius=16, fill="#FFFFFF")
    draw.text((MARGIN + 22, c_top + 14), f"CONSTRUCTORES ({len(constructors)})", font=fs_h, fill=muted)
    draw.line((MARGIN + 16, c_top + c_hdr - 4, W - MARGIN - 16, c_top + c_hdr - 4), fill=rule, width=2)

    for i, c in enumerate(constructors):
        col = 0 if i < c_rows else 1
        row = i if col == 0 else (i - c_rows)
        cx = MARGIN + 18 + col * (col_w + 12)
        ry = c_top + c_hdr + row * c_rh
        tc = _safe_color(c.get("team_color"))
        draw.rectangle((cx + 6, ry + 8, cx + 12, ry + c_rh - 8), fill=tc)
        draw.text((cx + 20, ry + (c_rh - 20) / 2), str(c.get("position") or "—"), font=f_dp, fill=muted)
        pts = str(c.get("points") or "0")
        pw = _tw(draw, pts, f_dpts)
        draw.text((cx + col_w - 18 - pw, ry + (c_rh - 20) / 2), pts, font=f_dpts, fill=ink)
        draw.text((cx + 62, ry + (c_rh - 20) / 2), _fit(draw, str(c.get("name") or ""), f_dn, col_w - 92 - pw), font=f_dn, fill=ink)

    return img


def _render_spanish_slide(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    focus = event.get("spanish_focus") or []
    img, draw = _new_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "ESPAÑOLES", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    surface = theme.get("surface", "#DCDFE4")

    y = _draw_header_block(draw, theme, "Seguimiento español", "Resumen completo de sesiones y Mundial", y=104)
    y += 12
    for sp in focus[:3]:
        entries = sp.get("entries") or []
        tc = _safe_color(entries[0].get("team_color") if entries else None)
        ch = min(380.0, 128.0 + max(1, len(entries)) * 54.0 + (48.0 if sp.get("standings") else 0.0))
        if y + ch > FOOTER_Y - 20:
            break
        _card(draw, (MARGIN, y, W - MARGIN, y + ch), theme, radius=18, fill="#FFFFFF")
        draw.rounded_rectangle((MARGIN, y, MARGIN + 10, y + ch), radius=4, fill=tc)
        draw.rounded_rectangle((MARGIN + 28, y + 24, MARGIN + 98, y + 94), radius=14, fill=theme.get("zone", surface))
        fd = _font("serif_bold", 34)
        num_txt = str(sp.get("number") or "—")
        nw = _tw(draw, num_txt, fd)
        draw.text((MARGIN + 28 + (70 - nw) / 2, y + 40), num_txt, font=fd, fill=ink)

        fn = _font("serif_bold", 34)
        fc = _font("sans", 20)
        draw.text((MARGIN + 118, y + 24), _fit(draw, str(sp.get("name") or ""), fn, W - 2 * MARGIN - 150), font=fn, fill=ink)
        draw.text((MARGIN + 118, y + 66), _fit(draw, f"{sp.get('code')} · Piloto español", fc, W - 2 * MARGIN - 150), font=fc, fill=muted)

        ey = y + 114
        if not entries:
            draw.text((MARGIN + 28, ey), "Sin registros en este bloque.", font=fc, fill=muted)
        else:
            f_sl = _font("sans_bold", 20)
            f_sp = _font("mono_bold", 22)
            for e in entries[:5]:
                draw.line((MARGIN + 28, ey - 6, W - MARGIN - 28, ey - 6), fill=surface, width=1)
                lbl = str(e.get("session_label") or e.get("session_code") or "")
                pos_txt = _fmt_pos(e.get("position_label"))
                extra = []
                if e.get("grid") and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"P{e['grid']} → {pos_txt}")
                if e.get("points") not in (None, "", "0", 0) and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"{e['points']} pts")
                if e.get("time_display") and e["time_display"] != "—":
                    extra.append(str(e["time_display"]))
                meta_txt = " · ".join(extra) or str(e.get("status_display") or e.get("gap_display") or "")
                draw.text((MARGIN + 28, ey + 6), _fit(draw, lbl, f_sl, 240), font=f_sl, fill=ink)
                draw.text((MARGIN + 280, ey + 6), pos_txt, font=f_sp, fill=accent)
                draw.text((MARGIN + 380, ey + 8), _fit(draw, meta_txt, fc, W - 2 * MARGIN - 410), font=fc, fill=muted)
                ey += 52

        st = sp.get("standings")
        if st:
            draw.line((MARGIN + 28, y + ch - 52, W - MARGIN - 28, y + ch - 52), fill=theme.get("rule", "#C4C9D1"), width=1)
            st_txt = f"Mundial: {_fmt_pos(st.get('position'))} · {st.get('points')} pts"
            draw.text((MARGIN + 28, y + ch - 40), st_txt, font=_font("mono_bold", 20), fill=ink)
        y += ch + 22

    return img


def _render_strategy_chunk_slide(
    event: dict[str, Any],
    strategies: list[dict[str, Any]],
    total_laps: int,
    chunk_label: str,
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    img, draw = _new_chrome(theme, kicker, f"ESTRATEGIAS · {chunk_label}", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    surface = theme.get("surface", "#DCDFE4")

    all_n = len((event.get("lupa") or {}).get("strategies") or [])
    y = _draw_header_block(
        draw,
        theme,
        "Estrategia de neumáticos",
        f"{all_n} pilotos · {chunk_label} · {total_laps} vueltas totales",
        y=102,
    )

    leg = [("#D92D20", "Blando"), ("#C99300", "Medio"), ("#4B525C", "Duro"), ("#1B7A43", "Intermedio"), ("#1D5FA7", "Lluvia")]
    lx = MARGIN
    fleg = _font("sans_bold", 17)
    for col, lbl in leg:
        draw.rounded_rectangle((lx, y + 2, lx + 16, y + 18), radius=3, fill=col)
        draw.text((lx + 24, y), lbl, font=fleg, fill=muted)
        lx += _tw(draw, lbl, fleg) + 52
    y += 42

    n_rows = max(1, len(strategies))
    card_top = y
    avail_h = (FOOTER_Y - 26) - (card_top + 30)
    rh = min(74.0, avail_h / n_rows)
    card_bot = card_top + 28 + n_rows * rh
    _card(draw, (MARGIN, card_top, W - MARGIN, card_bot), theme, radius=18, fill="#FFFFFF")

    bar_x0 = MARGIN + 186
    bar_x1 = W - MARGIN - 86
    bar_w = bar_x1 - bar_x0
    bar_h = min(40.0, rh * 0.56)

    f_pos = _font("mono_bold", 19)
    f_code = _font("sans_bold", 21)
    f_seg = _font("mono_bold", 15)
    f_st = _font("mono", 18)

    for i, st in enumerate(strategies):
        ry = card_top + 14 + i * rh
        cy_bar = ry + (rh - bar_h) / 2
        if i > 0:
            draw.line((MARGIN + 18, ry, W - MARGIN - 18, ry), fill=surface, width=1)
        pos_txt = _fmt_pos(st.get("position_label"))
        draw.text((MARGIN + 22, ry + (rh - 22) / 2), pos_txt, font=f_pos, fill=muted)
        tc = _safe_color(st.get("team_color"))
        draw.rectangle((MARGIN + 84, ry + 12, MARGIN + 92, ry + rh - 12), fill=tc)
        draw.text((MARGIN + 104, ry + (rh - 24) / 2), str(st.get("code") or "—"), font=f_code, fill=ink)

        bx = bar_x0
        for seg in st.get("stints") or []:
            laps = float(seg.get("laps") or 1)
            sw = max(14.0, (laps / max(1, total_laps)) * bar_w)
            seg_end = min(bar_x1, bx + sw)
            scol = _safe_color(seg.get("color"), "#4B525C")
            tcol = _safe_color(seg.get("text_color"), "#FFFFFF")
            draw.rectangle((bx, cy_bar, seg_end - 2, cy_bar + bar_h), fill=scol)
            comp = str(seg.get("compound_es") or "?")
            lbl = f"{comp[0]} {int(laps)}v" if (seg_end - bx) >= 68 else comp[:1]
            lw = _tw(draw, lbl, f_seg)
            if (seg_end - bx) >= lw + 6:
                draw.text((bx + (seg_end - bx - lw) / 2, cy_bar + (bar_h - 17) / 2), lbl, font=f_seg, fill=tcol)
            bx = seg_end
            if bx >= bar_x1:
                break

        stp_txt = f"{st.get('stops', 0)} p."
        stw = _tw(draw, stp_txt, f_st)
        draw.text((W - MARGIN - 22 - stw, ry + (rh - 20) / 2), stp_txt, font=f_st, fill=muted)

    return img


def _render_duels_slide(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    duels = list(event.get("teammate_duels") or [])
    img, draw = _new_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "DUELOS", idx, total)
    ink = theme.get("ink", "#14161A")

    y = _draw_header_block(draw, theme, "Duelos entre compañeros", f"{len(duels)} escuderías comparadas", y=104)
    y += 12
    avail_h = (FOOTER_Y - 28) - y
    rh = min(84.0, max(54.0, (avail_h - 10 * max(0, len(duels) - 1)) / max(1, len(duels))))
    f_team = _font("sans_bold", 24 if rh >= 70 else 20)
    f_vs = _font("mono_bold", 23 if rh >= 70 else 19)
    for d in duels:
        _card(draw, (MARGIN, y, W - MARGIN, y + rh), theme, radius=12, fill="#FFFFFF")
        tc = _safe_color(d.get("team_color"))
        draw.rounded_rectangle((MARGIN, y, MARGIN + 10, y + rh), radius=4, fill=tc)
        draw.text((MARGIN + 28, y + (rh - 26) / 2), _fit(draw, str(d.get("team") or ""), f_team, 420), font=f_team, fill=ink)
        win_txt = f"{_fmt_pos(d.get('winner_pos'))} {d.get('winner_code')}"
        los_txt = f"{_fmt_pos(d.get('loser_pos'))} {d.get('loser_code')}"
        rhs = f"{win_txt}  vs  {los_txt}"
        rw = _tw(draw, rhs, f_vs)
        draw.text((W - MARGIN - 28 - rw, y + (rh - 25) / 2), rhs, font=f_vs, fill=ink)
        y += rh + 10
    return img


def _render_insights_slide(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    lp = event.get("lupa") or {}
    insights = list(lp.get("insights") or [])
    stops = list(lp.get("fastest_stops") or [])
    pit_lbl = str(lp.get("pit_metric_label") or "Parada en cajón (s)")
    img, draw = _new_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "LECTURA Y CAJÓN", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    surface = theme.get("surface", "#DCDFE4")

    y = _draw_header_block(draw, theme, "Claves y paradas en cajón", "Lectura rápida de la carrera", y=104)
    y += 10

    if insights:
        box_h = 34 + len(insights[:4]) * 94
        _card(draw, (MARGIN, y, W - MARGIN, y + box_h), theme, radius=18, fill="#FFFFFF")
        iy = y + 26
        fb = _font("sans", 24)
        fnum = _font("mono_bold", 22)
        for i, txt in enumerate(insights[:4], start=1):
            draw.rounded_rectangle((MARGIN + 24, iy + 2, MARGIN + 60, iy + 38), radius=8, fill=accent)
            draw.text((MARGIN + 35, iy + 7), str(i), font=fnum, fill="#FFFFFF")
            for li, ln in enumerate(_wrap(draw, str(txt), fb, W - 2 * MARGIN - 110, max_lines=2)):
                draw.text((MARGIN + 80, iy + li * 30), ln, font=fb, fill=ink)
            iy += 92
        y += box_h + 24

    if stops and y + 130 <= FOOTER_Y - 24:
        card_bot = min(FOOTER_Y - 24, y + 62 + len(stops[:6]) * 64)
        _card(draw, (MARGIN, y, W - MARGIN, card_bot), theme, radius=18, fill="#FFFFFF")
        fh = _font("sans_bold", 18)
        draw.text((MARGIN + 24, y + 18), pit_lbl.upper(), font=fh, fill=muted)
        draw.line((MARGIN + 18, y + 52, W - MARGIN - 18, y + 52), fill=theme.get("rule", "#C4C9D1"), width=2)
        sy = y + 60
        f_r = _font("sans_bold", 22)
        f_m = _font("mono_bold", 22)
        for i, s in enumerate(stops[:6], start=1):
            if sy + 48 > card_bot - 6:
                break
            if i > 1:
                draw.line((MARGIN + 18, sy - 4, W - MARGIN - 18, sy - 4), fill=surface, width=1)
            tc = _safe_color(s.get("team_color"))
            draw.rectangle((MARGIN + 24, sy + 10, MARGIN + 32, sy + 46), fill=tc)
            dur = f"{float(s.get('duration_sec') or 0):.2f} s"
            meta = f"v.{s.get('lap')}   {dur}"
            mw = _tw(draw, meta, f_m)
            draw.text((MARGIN + 46, sy + 14), _fit(draw, f"{i}. {s.get('code')} · {s.get('team')}", f_r, W - 2 * MARGIN - 96 - mw), font=f_r, fill=ink)
            draw.text((W - MARGIN - 26 - mw, sy + 14), meta, font=f_m, fill=accent if i == 1 else ink)
            sy += 62

    return img


def _split_balanced(items: list[dict[str, Any]], max_per_slide: int = 12) -> list[tuple[str, list[dict[str, Any]]]]:
    n = len(items)
    if n == 0:
        return []
    if n <= max_per_slide:
        return [(f"P1–P{n}", items)]
    n_chunks = math.ceil(n / max_per_slide)
    chunk_size = math.ceil(n / n_chunks)
    out: list[tuple[str, list[dict[str, Any]]]] = []
    start = 0
    while start < n:
        end = min(n, start + chunk_size)
        out.append((f"P{start + 1}–P{end}", items[start:end]))
        start = end
    return out


def render_motor_carousel(event: dict[str, Any], out_dir: Path) -> dict[str, Any]:
    theme = get_theme(str(event.get("theme") or event.get("sport") or "f1"))
    block = str(event.get("block") or "")
    sessions = list(event.get("sessions") or [])

    if out_dir.exists():
        for old in out_dir.glob("slide_*.jpg"):
            old.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    plan: list[tuple[str, Any]] = [("cover", None)]

    if block == "sabado":
        q_sess = next((s for s in sessions if s.get("code") == "Q" and s.get("results")), None)
        if q_sess:
            plan.append(("grid_qualy", q_sess))
    elif block == "carrera":
        r_sess = next((s for s in sessions if s.get("code") == "RACE" and s.get("results")), None)
        if r_sess:
            plan.append(("grid_race", r_sess))

    for sess in sessions:
        res = list(sess.get("results") or [])
        if not res:
            continue
        for lbl, chunk in _split_balanced(res, max_per_slide=12):
            plan.append(("session_chunk", (sess, chunk, lbl)))

    if block == "lupa" and event.get("lupa"):
        lp = event["lupa"]
        strats = list(lp.get("strategies") or [])
        total_laps = int(lp.get("total_laps") or 1)
        for lbl, chunk in _split_balanced(strats, max_per_slide=12):
            plan.append(("strategy_chunk", (chunk, total_laps, lbl)))
        if lp.get("insights") or lp.get("fastest_stops"):
            plan.append(("insights", None))

    if event.get("spanish_focus"):
        plan.append(("spanish", None))

    if event.get("teammate_duels"):
        plan.append(("duels", None))

    st = event.get("standings") or {}
    if st.get("drivers") or st.get("constructors"):
        plan.append(("standings", None))

    total = len(plan)
    slide_paths: list[Path] = []
    for idx, (kind, payload) in enumerate(plan, start=1):
        if kind == "cover":
            im = _render_cover_slide(event, theme, idx, total)
        elif kind == "grid_qualy":
            im = _render_starting_grid_slide(event, payload, theme, idx, total, mode="qualy")
        elif kind == "grid_race":
            im = _render_starting_grid_slide(event, payload, theme, idx, total, mode="race_grid")
        elif kind == "session_chunk":
            sess, chunk, lbl = payload
            im = _render_session_chunk_slide(event, sess, chunk, lbl, theme, idx, total)
        elif kind == "strategy_chunk":
            chunk, tlaps, lbl = payload
            im = _render_strategy_chunk_slide(event, chunk, tlaps, lbl, theme, idx, total)
        elif kind == "insights":
            im = _render_insights_slide(event, theme, idx, total)
        elif kind == "spanish":
            im = _render_spanish_slide(event, theme, idx, total)
        elif kind == "duels":
            im = _render_duels_slide(event, theme, idx, total)
        elif kind == "standings":
            im = _render_standings_slide(event, theme, idx, total)
        else:
            continue

        out_path = out_dir / f"slide_{idx:02d}.jpg"
        im.convert("RGB").save(out_path, format="JPEG", quality=92, optimize=True)
        slide_paths.append(out_path)

    manifest = {
        "sport": event.get("sport", "f1"),
        "block": block,
        "gp_slug": event.get("gp_slug", ""),
        "season": event.get("season"),
        "round": event.get("round"),
        "format": "4x5",
        "width": W,
        "height": H,
        "count": len(slide_paths),
        "slide_count": len(slide_paths),
        "slides": [p.name for p in slide_paths],
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest
