from __future__ import annotations

import math
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from core.config import BRAND_NAME, get_theme
from core.renderer.motor_carousel_4x5 import (
    _fit,
    _font,
    _pill,
    _safe_color,
    _shrink,
    _tw,
    _wrap,
)

RW, RH = 1080, 1920
RM = 56
RIW = RW - 2 * RM
FOOTER_Y = 1694
CONTENT_BOT = 1662


def _fmt_pos(label: Any) -> str:
    txt = str(label if label is not None else "—").strip()
    if not txt or txt == "—":
        return "—"
    return f"P{txt}" if txt.isdigit() else txt


def _short_surname(full_name: str) -> str:
    parts = [p for p in str(full_name or "").strip().split() if p]
    if not parts:
        return "—"
    if len(parts) == 1:
        return parts[0]
    if len(parts) >= 3 and parts[-2].lower() in ("de", "del", "van", "von", "la", "di"):
        return f"{parts[-2]} {parts[-1]}"
    return parts[-1]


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


def _split_balanced(
    items: list[dict[str, Any]],
    max_per_frame: int = 12,
) -> list[tuple[str, list[dict[str, Any]]]]:
    n = len(items)
    if n == 0:
        return []
    if n <= max_per_frame:
        return [(f"P1–P{n}", items)]
    n_chunks = math.ceil(n / max_per_frame)
    chunk_size = math.ceil(n / n_chunks)
    out: list[tuple[str, list[dict[str, Any]]]] = []
    start = 0
    while start < n:
        end = min(n, start + chunk_size)
        out.append((f"P{start + 1}–P{end}", items[start:end]))
        start = end
    return out


def _reel_chrome(
    theme: dict[str, str],
    kicker: str,
    right_lbl: str,
    idx: int,
    total: int,
) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    paper = theme.get("paper", "#E6E8EB")
    accent = theme.get("accent", "#B81D24")
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    rule = theme.get("rule", "#C4C9D1")
    label = str(theme.get("label") or "Fórmula 1")

    img = Image.new("RGB", (RW, RH), paper)
    d = ImageDraw.Draw(img)

    d.rectangle((0, 0, RW, 16), fill=accent)

    fk = _font("sans_bold", 24)
    fr = _font("sans_bold", 22)
    d.text((RM, 96), _fit(d, kicker.upper(), fk, 600), font=fk, fill=accent)
    rl_txt = _fit(d, right_lbl.upper(), fr, 340)
    d.text((RW - RM - _tw(d, rl_txt, fr), 98), rl_txt, font=fr, fill=muted)
    d.line((RM, 146, RW - RM, 146), fill=ink, width=3)

    d.line((RM, FOOTER_Y, RW - RM, FOOTER_Y), fill=rule, width=2)
    fb = _font("sans_bold", 22)
    d.text((RM, 1712), f"{BRAND_NAME.upper()} · {label.upper()}", font=fb, fill=muted)
    cnt = f"{idx} / {total}"
    d.text((RW - RM - _tw(d, cnt, fb), 1712), cnt, font=fb, fill=ink)

    bar_y = 1756
    seg_gap = 8
    seg_w = (RIW - seg_gap * max(0, total - 1)) / max(1, total)
    for i in range(total):
        sx = RM + i * (seg_w + seg_gap)
        d.rounded_rectangle(
            (sx, bar_y, sx + seg_w, bar_y + 6),
            radius=3,
            fill=accent if i < idx else rule,
        )

    return img, d


def _reel_card(
    d: ImageDraw.ImageDraw,
    box: tuple[float, float, float, float],
    theme: dict[str, str],
    fill: str = "#FFFFFF",
    outline: str | None = None,
    radius: int = 22,
    width: int = 2,
) -> None:
    d.rounded_rectangle(
        box,
        radius=radius,
        fill=fill,
        outline=outline or theme.get("rule", "#C4C9D1"),
        width=width,
    )


def _draw_title(
    d: ImageDraw.ImageDraw,
    theme: dict[str, str],
    title: str,
    subtitle: str = "",
    y: float = 186,
) -> float:
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    ft = _shrink(d, title, "serif_bold", 60, 38, RIW)
    d.text((RM, y), _fit(d, title, ft, RIW), font=ft, fill=ink)
    bbox = d.textbbox((RM, y), title, font=ft)
    next_y = bbox[3] + 12
    if subtitle:
        fs = _font("sans", 27)
        d.text((RM, next_y), _fit(d, subtitle, fs, RIW), font=fs, fill=muted)
        sbox = d.textbbox((RM, next_y), subtitle, font=fs)
        next_y = sbox[3] + 22
    return next_y


def _frame_cover(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    date_lbl = str(event.get("date_label") or "")
    img, d = _reel_chrome(theme, kicker, date_lbl, idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    pos_col = theme.get("positive", "#1B5E4A")
    surface = theme.get("surface", "#DCDFE4")

    y = 200.0
    blk_lbl = str(event.get("block_label") or event.get("block") or "Resumen").upper()
    pill_txt = f"{blk_lbl} · SPRINT" if event.get("is_sprint_weekend") else blk_lbl
    fp = _font("sans_bold", 24)
    _pill(d, RM, y, _fit(d, pill_txt, fp, RIW), ink, "#FFFFFF", fp, px=24, h=52)
    y += 80

    headline = str(event.get("headline") or event.get("event_name") or "Gran Premio")
    fh = _font("serif_bold", 72)
    for ln in _wrap(d, headline, fh, RIW, 4):
        d.text((RM, y), ln, font=fh, fill=ink)
        y += 82

    sub = str(event.get("subtitle") or "")
    if sub:
        y += 14
        fs = _font("sans", 32)
        for ln in _wrap(d, sub, fs, RIW, 3):
            d.text((RM, y), ln, font=fs, fill=muted)
            y += 42

    place = " · ".join(
        str(x) for x in (event.get("circuit"), event.get("locality"), event.get("country")) if x
    )
    if place:
        y += 16
        d.text((RM, y), _fit(d, place, _font("sans_bold", 26), RIW), font=_font("sans_bold", 26), fill=accent)
        y += 48

    y = max(y + 24, 790.0)
    block = str(event.get("block") or "")
    sessions = event.get("sessions") or []

    if block == "lupa" and event.get("lupa"):
        lp = event["lupa"]
        cy, ch = y, 440.0
        _reel_card(d, (RM, cy, RW - RM, cy + ch), theme, fill="#FFFFFF")
        d.text((RM + 40, cy + 36), "DESTACADO DE LA LUPA", font=_font("sans_bold", 23), fill=accent)
        fl = lp.get("fastest_lap")
        bg = (lp.get("biggest_gainers") or [None])[0]
        stop = (lp.get("fastest_stops") or [None])[0]
        pit_lbl = str(lp.get("pit_metric_label") or "Parada en cajón (s)")
        iy = cy + 98
        if fl:
            d.text(
                (RM + 40, iy),
                _fit(d, f"Vuelta rápida: {fl.get('time')} ({fl.get('code')})", _font("mono_bold", 38), RIW - 80),
                font=_font("mono_bold", 38),
                fill=ink,
            )
            iy += 74
        if bg:
            d.text(
                (RM + 40, iy),
                _fit(d, f"Remontada: +{bg.get('gain')} · {bg.get('code')} (P{bg.get('grid')} → P{bg.get('finish')})", _font("sans_bold", 31), RIW - 80),
                font=_font("sans_bold", 31),
                fill=pos_col,
            )
            iy += 70
        if stop:
            d.text(
                (RM + 40, iy),
                _fit(d, f"{pit_lbl}: {float(stop.get('duration_sec') or 0):.2f} s ({stop.get('code')} · {stop.get('team')})", _font("sans_bold", 29), RIW - 80),
                font=_font("sans_bold", 29),
                fill=accent,
            )
        d.text(
            (RM + 40, cy + ch - 62),
            f"{lp.get('total_laps', '—')} vueltas · {len(lp.get('strategies') or [])} estrategias analizadas",
            font=_font("sans", 26),
            fill=muted,
        )
        y = cy + ch + 30
    else:
        primary = next((s for s in sessions if s.get("code") in ("RACE", "Q", "SPR")), None) or (sessions[-1] if sessions else None)
        results = (primary.get("results") or []) if primary else []
        top3 = results[:3]
        if top3:
            cy, ch = y, 500.0
            _reel_card(d, (RM, cy, RW - RM, cy + ch), theme, fill="#FFFFFF")
            lbl_top = f"TOP 3 · {str(primary.get('label_es') or '').upper()}  ({len(results)} PILOTOS)"
            d.text((RM + 36, cy + 32), _fit(d, lbl_top, _font("sans_bold", 22), RIW - 72), font=_font("sans_bold", 22), fill=accent)
            ry = cy + 88
            for r in top3:
                tc = _safe_color(r.get("team_color"))
                rh = 116
                d.rounded_rectangle((RM + 30, ry, RW - RM - 30, ry + rh), radius=16, fill=theme.get("card", "#F4F5F7"))
                d.rectangle((RM + 30, ry, RM + 42, ry + rh), fill=tc)
                pos_txt = _fmt_pos(r.get("position_label"))
                d.text((RM + 64, ry + 34), pos_txt, font=_font("mono_bold", 40), fill=accent if r.get("position") == 1 else ink)
                val_txt = str(r.get("time_display") or r.get("gap_display") or "—")
                fv = _font("mono_bold", 30)
                vw = _tw(d, val_txt, fv)
                d.text((RW - RM - 56 - vw, ry + 38), val_txt, font=fv, fill=ink)
                name_max = RIW - 280 - vw
                d.text((RM + 186, ry + 20), _fit(d, str(r.get("name") or ""), _font("serif_bold", 36), name_max), font=_font("serif_bold", 36), fill=ink)
                d.text((RM + 186, ry + 68), _fit(d, f"{r.get('team')} · #{r.get('number')}", _font("sans", 24), name_max), font=_font("sans", 24), fill=muted)
                ry += rh + 16
            y = cy + ch + 30
        else:
            note = str(event.get("context_note") or "Aún no hay resultados publicados para este bloque.")
            _reel_card(d, (RM, y, RW - RM, y + 260), theme, fill=surface)
            ny = y + 48
            for ln in _wrap(d, note, _font("sans", 32), RIW - 80, 4):
                d.text((RM + 40, ny), ln, font=_font("sans", 32), fill=ink)
                ny += 44
            y += 290

    focus = event.get("spanish_focus") or []
    if focus and y + 180 <= CONTENT_BOT:
        _reel_card(d, (RM, y, RW - RM, y + 174), theme, fill=surface, radius=18)
        d.text((RM + 30, y + 20), "SEGUIMIENTO ESPAÑOL", font=_font("sans_bold", 20), fill=accent)
        n_sp = max(1, min(len(focus), 2))
        cw = (RIW - 60 - (n_sp - 1) * 18) / n_sp
        for i, sp in enumerate(focus[:2]):
            cx = RM + 30 + i * (cw + 18)
            entries = sp.get("entries") or []
            last_e = entries[-1] if entries else None
            tc = _safe_color(last_e.get("team_color") if last_e else None)
            d.rounded_rectangle((cx, y + 58, cx + cw, y + 150), radius=12, fill="#FFFFFF")
            d.rectangle((cx, y + 58, cx + 10, y + 150), fill=tc)
            d.text((cx + 26, y + 70), _fit(d, str(sp.get("name") or ""), _font("sans_bold", 25), cw - 40), font=_font("sans_bold", 25), fill=ink)
            st_txt = f"{last_e.get('session_label') or last_e.get('session_code')}: {_fmt_pos(last_e.get('position_label'))}" if last_e else "Sin datos en este bloque"
            d.text((cx + 26, y + 106), _fit(d, st_txt, _font("mono_bold", 22), cw - 40), font=_font("mono_bold", 22), fill=muted)

    return img


def _frame_starting_grid(
    event: dict[str, Any],
    session: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
    mode: str = "qualy",
) -> Image.Image:
    """Fotograma vertical 9:16 con la parrilla de salida completa escalonada."""
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    right_lbl = "PARRILLA DE SALIDA" if mode == "race_grid" else "PARRILLA PROVISIONAL"
    img, d = _reel_chrome(theme, kicker, right_lbl, idx, total)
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
        title = f"Parrilla de salida ({len(results)})"
        subtitle = "Orden real de salida · impares izq., pares escalonados dcha."
    else:
        for r in results:
            p = r.get("position")
            if isinstance(p, int) and p > 0:
                placed.append(r)
            else:
                tail.append(r)
        placed.sort(key=lambda r: int(r["position"]))
        title = f"Parrilla provisional ({len(results)})"
        subtitle = "Clasificación antes de posibles sanciones"

    y_after = _draw_title(d, theme, title, subtitle, y=178)

    track_top = y_after + 6
    track_bot = CONTENT_BOT
    d.rounded_rectangle(
        (RM, track_top, RW - RM, track_bot),
        radius=24,
        fill="#CDD2DA",
        outline="#B1B8C2",
        width=3,
    )

    line_y = track_top + 24
    line_h = 22
    fmk = _font("mono_bold", 19)
    pole_pw = _pill(d, RM + 24, line_y - 6, "POLE", "#FFFFFF", accent, fmk, px=16, h=34)

    sal_txt = "SALIDA"
    sal_tw = _tw(d, sal_txt, fmk)
    sal_pw = sal_tw + 48
    sal_x = RW - RM - 24 - sal_pw
    d.rounded_rectangle((sal_x, line_y - 6, sal_x + sal_pw, line_y + 28), radius=17, fill="#FFFFFF")
    sbbox = d.textbbox((0, 0), sal_txt, font=fmk)
    sty = (line_y - 6) + (34 - (sbbox[3] - sbbox[1])) / 2 - sbbox[1]
    d.text((sal_x + 14, sty), sal_txt, font=fmk, fill=ink)
    ax = sal_x + 14 + sal_tw + 16
    ay = line_y + 11
    d.polygon([(ax, ay - 7), (ax - 6, ay + 5), (ax + 6, ay + 5)], fill=accent)

    check_x0 = RM + 24 + pole_pw + 14
    check_x1 = sal_x - 14
    sq = 11
    cx, ci = check_x0, 0
    while cx < check_x1:
        w_sq = min(sq, check_x1 - cx)
        c0 = "#14161A" if ci % 2 == 0 else "#FFFFFF"
        c1 = "#FFFFFF" if ci % 2 == 0 else "#14161A"
        d.rectangle((cx, line_y, cx + w_sq, line_y + 11), fill=c0)
        d.rectangle((cx, line_y + 11, cx + w_sq, line_y + line_h), fill=c1)
        cx += sq
        ci += 1

    tail_h = 56 if tail else 0
    grid_top = line_y + line_h + 24
    grid_bot = track_bot - 22 - tail_h
    rows = max(1, math.ceil(len(placed) / 2))
    stagger = 30 if rows <= 11 else 22
    row_gap = 10 if rows <= 11 else 8
    center_gap = 38
    il, ir = RM + 22, RW - RM - 22
    slot_w = (ir - il - center_gap) / 2
    slot_h = max(72.0, (grid_bot - grid_top - stagger - row_gap * (rows - 1)) / rows)

    mid_x = RW / 2
    dy = grid_top
    while dy < grid_bot - 8:
        d.line((mid_x, dy, mid_x, min(grid_bot, dy + 22)), fill="#EAECEF", width=3)
        dy += 38

    f_pos = _font("mono_bold", 23 if slot_h >= 92 else 20)
    f_name = _font("sans_bold", 26 if slot_h >= 94 else 22)
    f_team = _font("sans", 18 if slot_h >= 92 else 16)
    f_met = _font("mono_bold", 20 if slot_h >= 92 else 17)
    f_es = _font("sans_bold", 14)

    for i, r in enumerate(placed):
        col = i % 2
        row = i // 2
        sx = il if col == 0 else (mid_x + center_gap / 2)
        sy = grid_top + row * (slot_h + row_gap) + (stagger if col == 1 else 0)
        ex, ey = sx + slot_w, sy + slot_h

        d.line((sx, sy, ex, sy), fill="#FFFFFF", width=4)
        d.line((sx, sy, sx, ey - 12), fill="#FFFFFF", width=4)
        d.line((ex, sy, ex, ey - 12), fill="#FFFFFF", width=4)

        ix0, iy0, ix1, iy1 = sx + 7, sy + 7, ex - 7, ey - 3
        is_pole = (i == 0)
        is_spanish = _is_es(r, sp_nums, sp_codes)
        d.rounded_rectangle(
            (ix0, iy0, ix1, iy1),
            radius=9,
            fill="#FFFFFF" if is_pole else "#F4F5F7",
            outline=accent if is_spanish else "#B5BCC6",
            width=3 if is_spanish else 1,
        )
        d.rounded_rectangle((ix0 + 1, iy0 + 1, ix0 + 11, iy1 - 1), radius=4, fill=_safe_color(r.get("team_color")))

        gp = int(r["grid"]) if mode == "race_grid" else int(r["position"])
        d.text((ix0 + 20, iy0 + 10), f"P{gp}", font=f_pos, fill=accent if is_pole else ink)

        surname = _short_surname(str(r.get("name") or r.get("code") or ""))
        name_x = ix0 + 78
        name_max = (ix1 - ix0) - (156 if is_spanish else 102)
        fit_nm = _fit(d, surname, f_name, name_max)
        d.text((name_x, iy0 + 8), fit_nm, font=f_name, fill=ink)
        if is_spanish:
            px_es = min(ix1 - 46, name_x + _tw(d, fit_nm, f_name) + 8)
            d.rounded_rectangle((px_es, iy0 + 12, px_es + 34, iy0 + 34), radius=5, fill=accent)
            d.text((px_es + 7, iy0 + 15), "ES", font=f_es, fill="#FFFFFF")

        if mode == "race_grid":
            fin_txt = _fmt_pos(r.get("position_label"))
            gain = r.get("gain")
            if not r.get("is_classified", True):
                met_txt, met_col = str(r.get("status_display") or fin_txt), accent
            elif isinstance(gain, int) and gain > 0:
                met_txt, met_col = f"Meta {fin_txt} (+{gain})", pos_col
            elif isinstance(gain, int) and gain < 0:
                met_txt, met_col = f"Meta {fin_txt} ({gain})", accent
            else:
                met_txt, met_col = f"Meta {fin_txt}", ink
        else:
            met_txt, met_col = str(r.get("time_display") or "—"), ink

        bot_y = iy1 - (29 if slot_h >= 92 else 25)
        mw = _tw(d, met_txt, f_met)
        d.text((ix1 - 14 - mw, bot_y), met_txt, font=f_met, fill=met_col)
        d.text((ix0 + 20, bot_y + 1), _fit(d, str(r.get("team") or ""), f_team, max(60, (ix1 - ix0) - 42 - mw)), font=f_team, fill=muted)

    if tail:
        ty = track_bot - tail_h + 8
        d.line((il, ty - 6, ir, ty - 6), fill="#FFFFFF", width=2)
        prefix = "PIT LANE: " if mode == "race_grid" else "SIN TIEMPO / NC: "
        tail_str = prefix + " · ".join(
            f"{_short_surname(str(r.get('name') or r.get('code') or ''))} ({r.get('code')})" for r in tail
        )
        d.text((il, ty + 6), _fit(d, tail_str, _font("sans_bold", 19), ir - il), font=_font("sans_bold", 19), fill=ink)

    return img


def _frame_session_chunk(
    event: dict[str, Any],
    session: dict[str, Any],
    rows: list[dict[str, Any]],
    chunk_label: str,
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    code = str(session.get("code") or "")
    is_race = code in ("RACE", "SPR")
    is_qualy = code == "Q"
    all_n = len(session.get("results") or [])
    kicker = str(event.get("kicker") or "FÓRMULA 1")
    right_lbl = f"{str(session.get('label_es') or code)} · {chunk_label}"
    img, d = _reel_chrome(theme, kicker, right_lbl, idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    pos_col = theme.get("positive", "#1B5E4A")
    surface = theme.get("surface", "#DCDFE4")
    sp_nums, sp_codes = _spanish_ids(event)

    sub = f"{all_n} pilotos · {chunk_label} · {'Puntos y estado' if is_race else 'Tiempos oficiales'}"
    y_after = _draw_title(d, theme, str(session.get("label_es") or code), sub, y=184)

    card_top = y_after + 6
    hdr_h = 62
    n_rows = max(1, len(rows))
    row_h = min(110.0, (CONTENT_BOT - card_top - hdr_h) / n_rows)
    card_bot = card_top + hdr_h + n_rows * row_h
    _reel_card(d, (RM, card_top, RW - RM, card_bot), theme, fill="#FFFFFF")

    fh = _font("sans_bold", 19)
    d.text((RM + 28, card_top + 20), "POS", font=fh, fill=muted)
    d.text((RM + 132, card_top + 20), "PILOTO / EQUIPO", font=fh, fill=muted)
    if is_race:
        d.text((RW - RM - 295, card_top + 20), "TIEMPO / ESTADO", font=fh, fill=muted)
        d.text((RW - RM - 30 - _tw(d, "PTS", fh), card_top + 20), "PTS", font=fh, fill=muted)
    elif is_qualy:
        d.text((RW - RM - 315, card_top + 20), "FASE", font=fh, fill=muted)
        d.text((RW - RM - 30 - _tw(d, "MEJOR TIEMPO", fh), card_top + 20), "MEJOR TIEMPO", font=fh, fill=muted)
    else:
        d.text((RW - RM - 30 - _tw(d, "MEJOR / DIF.", fh), card_top + 20), "MEJOR / DIF.", font=fh, fill=muted)
    d.line((RM + 20, card_top + hdr_h, RW - RM - 20, card_top + hdr_h), fill=theme.get("rule", "#C4C9D1"), width=2)

    f_pos = _font("mono_bold", 30 if row_h >= 92 else 25)
    f_gain = _font("mono_bold", 20)
    f_name = _font("sans_bold", 30 if row_h >= 92 else 26)
    f_team = _font("sans", 22 if row_h >= 92 else 19)
    f_val = _font("mono_bold", 26 if row_h >= 92 else 23)
    f_pts = _font("mono_bold", 30 if row_h >= 92 else 25)
    f_es = _font("sans_bold", 14)

    for i, r in enumerate(rows):
        ry = card_top + hdr_h + i * row_h
        is_spanish = _is_es(r, sp_nums, sp_codes)
        if is_spanish:
            d.rectangle((RM + 3, ry + 1, RW - RM - 3, ry + row_h - 1), fill="#F8ECEC")
        elif i % 2 == 1:
            d.rectangle((RM + 3, ry + 1, RW - RM - 3, ry + row_h - 1), fill=theme.get("card", "#F4F5F7"))
        if i > 0:
            d.line((RM + 20, ry, RW - RM - 20, ry), fill=surface, width=1)

        d.rectangle((RM + 14, ry + 12, RM + 24, ry + row_h - 12), fill=_safe_color(r.get("team_color")))

        pos_lbl = str(r.get("position_label") or "—")
        d.text((RM + 36, ry + (row_h - 32) / 2), pos_lbl, font=f_pos, fill=accent if not pos_lbl.isdigit() else ink)
        if is_race and pos_lbl.isdigit() and isinstance(r.get("gain"), int) and r["gain"] != 0:
            g = r["gain"]
            d.text((RM + 78, ry + (row_h - 20) / 2 + 2), f"+{g}" if g > 0 else str(g), font=f_gain, fill=pos_col if g > 0 else accent)

        name_txt = str(r.get("name") or r.get("code") or "—")
        fit_nm = _fit(d, name_txt, f_name, 390 if is_spanish else 440)
        ny = ry + row_h * 0.16
        d.text((RM + 132, ny), fit_nm, font=f_name, fill=ink)
        if is_spanish:
            px = RM + 132 + _tw(d, fit_nm, f_name) + 10
            d.rounded_rectangle((px, ny + 6, px + 36, ny + 28), radius=5, fill=accent)
            d.text((px + 8, ny + 9), "ES", font=f_es, fill="#FFFFFF")

        sub_meta = f"{r.get('team')} · {r.get('code')}"
        if is_race and r.get("grid"):
            sub_meta += f" · sal. P{r.get('grid')}"
        elif is_race and r.get("grid") == 0:
            sub_meta += " · pit lane"
        if is_race and r.get("fastest_lap_rank") == 1:
            sub_meta += " · VR"
        d.text((RM + 132, ry + row_h * 0.56), _fit(d, sub_meta, f_team, 460), font=f_team, fill=muted)

        if is_race:
            t_txt = str(r.get("time_display") or r.get("status_display") or "—")
            pts_txt = str(r.get("points") or "0")
            d.text((RW - RM - 295, ry + (row_h - 28) / 2), _fit(d, t_txt, f_val, 190), font=f_val, fill=ink if r.get("is_classified", True) else accent)
            d.text((RW - RM - 30 - _tw(d, pts_txt, f_pts), ry + (row_h - 32) / 2), pts_txt, font=f_pts, fill=ink if pts_txt != "0" else muted)
        elif is_qualy:
            phase = str(r.get("status_display") or "—")
            d.text((RW - RM - 315, ry + (row_h - 24) / 2), _fit(d, phase, f_team, 90), font=f_team, fill=muted)
            t_txt = str(r.get("time_display") or "—")
            d.text((RW - RM - 30 - _tw(d, t_txt, f_val), ry + (row_h - 28) / 2), t_txt, font=f_val, fill=ink)
        else:
            t_txt = str(r.get("time_display") or r.get("gap_display") or "—")
            d.text((RW - RM - 30 - _tw(d, t_txt, f_val), ry + (row_h - 28) / 2), t_txt, font=f_val, fill=ink)

    return img


def _frame_standings(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    st = event.get("standings") or {}
    drivers = list(st.get("drivers") or [])
    constructors = list(st.get("constructors") or [])
    img, d = _reel_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "MUNDIALES COMPLETOS", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    rule = theme.get("rule", "#C4C9D1")
    sp_nums, sp_codes = _spanish_ids(event)

    y_after = _draw_title(d, theme, "Mundiales tras el GP", f"Pilotos ({len(drivers)}) · Constructores ({len(constructors)})", y=184)

    d_rows = max(1, math.ceil(len(drivers) / 2))
    d_top, d_hdr = y_after + 6, 58
    d_rh = min(64.0, max(44.0, 790.0 / d_rows))
    d_bot = d_top + d_hdr + d_rows * d_rh + 14
    _reel_card(d, (RM, d_top, RW - RM, d_bot), theme, fill="#FFFFFF")
    fh = _font("sans_bold", 20)
    d.text((RM + 26, d_top + 18), f"PILOTOS ({len(drivers)})", font=fh, fill=theme.get("accent", "#B81D24"))
    d.line((RM + 20, d_top + d_hdr - 4, RW - RM - 20, d_top + d_hdr - 4), fill=rule, width=2)

    col_w = (RIW - 52) / 2
    fp, fn, fpts = _font("mono_bold", 22), _font("sans_bold", 22), _font("mono_bold", 22)
    for i, row in enumerate(drivers):
        col = 0 if i < d_rows else 1
        r_i = i if col == 0 else (i - d_rows)
        cx = RM + 20 + col * (col_w + 12)
        ry = d_top + d_hdr + r_i * d_rh
        if _is_es(row, sp_nums, sp_codes):
            d.rounded_rectangle((cx, ry + 3, cx + col_w - 6, ry + d_rh - 3), radius=8, fill="#F8ECEC")
        d.rectangle((cx + 8, ry + 10, cx + 15, ry + d_rh - 10), fill=_safe_color(row.get("team_color")))
        d.text((cx + 24, ry + (d_rh - 24) / 2), str(row.get("position") or "—"), font=fp, fill=muted)
        pts = str(row.get("points") or "0")
        pw = _tw(d, pts, fpts)
        d.text((cx + col_w - 20 - pw, ry + (d_rh - 24) / 2), pts, font=fpts, fill=ink)
        nm = _short_surname(str(row.get("name") or row.get("code") or ""))
        d.text((cx + 72, ry + (d_rh - 24) / 2), _fit(d, f"{nm} ({row.get('code')})", fn, col_w - 104 - pw), font=fn, fill=ink)

    c_rows = max(1, math.ceil(len(constructors) / 2))
    c_top, c_hdr = d_bot + 26, 58
    c_rh = min(62.0, max(44.0, (CONTENT_BOT - c_top - c_hdr - 14) / c_rows))
    c_bot = c_top + c_hdr + c_rows * c_rh + 14
    _reel_card(d, (RM, c_top, RW - RM, c_bot), theme, fill="#FFFFFF")
    d.text((RM + 26, c_top + 18), f"CONSTRUCTORES ({len(constructors)})", font=fh, fill=theme.get("accent", "#B81D24"))
    d.line((RM + 20, c_top + c_hdr - 4, RW - RM - 20, c_top + c_hdr - 4), fill=rule, width=2)

    for i, row in enumerate(constructors):
        col = 0 if i < c_rows else 1
        r_i = i if col == 0 else (i - c_rows)
        cx = RM + 20 + col * (col_w + 12)
        ry = c_top + c_hdr + r_i * c_rh
        d.rectangle((cx + 8, ry + 10, cx + 15, ry + c_rh - 10), fill=_safe_color(row.get("team_color")))
        d.text((cx + 24, ry + (c_rh - 24) / 2), str(row.get("position") or "—"), font=fp, fill=muted)
        pts = str(row.get("points") or "0")
        pw = _tw(d, pts, fpts)
        d.text((cx + col_w - 20 - pw, ry + (c_rh - 24) / 2), pts, font=fpts, fill=ink)
        d.text((cx + 72, ry + (c_rh - 24) / 2), _fit(d, str(row.get("name") or ""), fn, col_w - 104 - pw), font=fn, fill=ink)

    return img


def _frame_strategy_chunk(
    event: dict[str, Any],
    strategies: list[dict[str, Any]],
    total_laps: int,
    chunk_label: str,
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    img, d = _reel_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), f"ESTRATEGIAS · {chunk_label}", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    surface = theme.get("surface", "#DCDFE4")
    all_n = len((event.get("lupa") or {}).get("strategies") or [])

    y = _draw_title(d, theme, "Estrategia de neumáticos", f"{all_n} pilotos · {chunk_label} · {total_laps} vueltas", y=184)

    leg = [("#D92D20", "Blando"), ("#C99300", "Medio"), ("#4B525C", "Duro"), ("#1B7A43", "Intermedio"), ("#1D5FA7", "Lluvia")]
    lx = RM
    fleg = _font("sans_bold", 20)
    for col, lbl in leg:
        d.rounded_rectangle((lx, y + 3, lx + 20, y + 23), radius=4, fill=col)
        d.text((lx + 28, y), lbl, font=fleg, fill=muted)
        lx += _tw(d, lbl, fleg) + 52
    y += 50

    card_top = y
    n_rows = max(1, len(strategies))
    rh = min(104.0, (CONTENT_BOT - card_top - 36) / n_rows)
    card_bot = card_top + 32 + n_rows * rh
    _reel_card(d, (RM, card_top, RW - RM, card_bot), theme, fill="#FFFFFF")

    bar_x0, bar_x1 = RM + 208, RW - RM - 98
    bar_w = bar_x1 - bar_x0
    bar_h = min(54.0, rh * 0.56)

    f_pos, f_code, f_seg, f_st = _font("mono_bold", 24), _font("sans_bold", 25), _font("mono_bold", 18), _font("mono", 22)

    for i, st in enumerate(strategies):
        ry = card_top + 16 + i * rh
        cy_bar = ry + (rh - bar_h) / 2
        if i > 0:
            d.line((RM + 20, ry, RW - RM - 20, ry), fill=surface, width=1)
        d.text((RM + 26, ry + (rh - 26) / 2), _fmt_pos(st.get("position_label")), font=f_pos, fill=muted)
        d.rectangle((RM + 102, ry + 16, RM + 112, ry + rh - 16), fill=_safe_color(st.get("team_color")))
        d.text((RM + 126, ry + (rh - 28) / 2), str(st.get("code") or "—"), font=f_code, fill=ink)

        bx = bar_x0
        for seg in st.get("stints") or []:
            laps = float(seg.get("laps") or 1)
            seg_end = min(bar_x1, bx + max(16.0, (laps / max(1, total_laps)) * bar_w))
            d.rectangle((bx, cy_bar, seg_end - 2, cy_bar + bar_h), fill=_safe_color(seg.get("color"), "#4B525C"))
            comp = str(seg.get("compound_es") or "?")
            lbl = f"{comp[0]} {int(laps)}v" if (seg_end - bx) >= 74 else comp[:1]
            lw = _tw(d, lbl, f_seg)
            if (seg_end - bx) >= lw + 8:
                d.text((bx + (seg_end - bx - lw) / 2, cy_bar + (bar_h - 20) / 2), lbl, font=f_seg, fill=_safe_color(seg.get("text_color"), "#FFFFFF"))
            bx = seg_end
            if bx >= bar_x1:
                break

        stp_txt = f"{st.get('stops', 0)} p."
        d.text((RW - RM - 26 - _tw(d, stp_txt, f_st), ry + (rh - 24) / 2), stp_txt, font=f_st, fill=muted)

    return img


def _frame_spanish(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    focus = event.get("spanish_focus") or []
    img, d = _reel_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "ESPAÑOLES", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    surface = theme.get("surface", "#DCDFE4")

    y = _draw_title(d, theme, "Seguimiento español", "Todas las sesiones del bloque y Mundial", y=184) + 12
    for sp in focus[:3]:
        entries = sp.get("entries") or []
        tc = _safe_color(entries[0].get("team_color") if entries else None)
        ch = min(560.0, 178.0 + max(1, len(entries)) * 68.0 + (72.0 if sp.get("standings") else 0.0))
        if y + ch > CONTENT_BOT:
            break
        _reel_card(d, (RM, y, RW - RM, y + ch), theme, fill="#FFFFFF")
        d.rounded_rectangle((RM, y, RM + 14, y + ch), radius=6, fill=tc)
        d.text((RM + 42, y + 32), f"#{sp.get('number', '—')} · {sp.get('code', '')}", font=_font("mono_bold", 26), fill=accent)
        d.text((RM + 42, y + 74), _fit(d, str(sp.get("name") or ""), _font("serif_bold", 46), RIW - 96), font=_font("serif_bold", 46), fill=ink)

        ry = y + 152
        if not entries:
            d.text((RM + 42, ry), "Sin registros en este bloque.", font=_font("sans", 28), fill=muted)
        else:
            for e in entries[:5]:
                d.line((RM + 42, ry - 8, RW - RM - 36, ry - 8), fill=surface, width=2)
                d.text((RM + 42, ry + 10), _fit(d, str(e.get("session_label") or e.get("session_code") or ""), _font("sans_bold", 27), 290), font=_font("sans_bold", 27), fill=ink)
                pos_txt = _fmt_pos(e.get("position_label"))
                d.text((RM + 350, ry + 6), pos_txt, font=_font("mono_bold", 34), fill=accent)
                extra = []
                if e.get("grid") and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"P{e['grid']} → {pos_txt}")
                if e.get("points") not in (None, "", "0", 0) and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"{e['points']} pts")
                if e.get("time_display") and e["time_display"] != "—":
                    extra.append(str(e["time_display"]))
                info = " · ".join(extra) or str(e.get("status_display") or e.get("gap_display") or "")
                fi = _font("mono", 24)
                info_fit = _fit(d, info, fi, 430)
                d.text((RW - RM - 38 - _tw(d, info_fit, fi), ry + 14), info_fit, font=fi, fill=muted)
                ry += 66

        st = sp.get("standings")
        if st:
            d.line((RM + 42, y + ch - 72, RW - RM - 36, y + ch - 72), fill=theme.get("rule", "#C4C9D1"), width=2)
            d.text((RM + 42, y + ch - 52), f"Mundial: {_fmt_pos(st.get('position'))} · {st.get('points')} pts", font=_font("mono_bold", 28), fill=ink)
        y += ch + 30

    return img


def _frame_duels(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    duels = list(event.get("teammate_duels") or [])
    img, d = _reel_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "DUELOS", idx, total)
    ink = theme.get("ink", "#14161A")
    y = _draw_title(d, theme, "Duelos entre compañeros", f"{len(duels)} escuderías comparadas", y=184) + 12
    avail_h = CONTENT_BOT - y
    rh = min(108.0, max(66.0, (avail_h - 14 * max(0, len(duels) - 1)) / max(1, len(duels))))
    f_team = _font("sans_bold", 28 if rh >= 88 else 24)
    f_vs = _font("mono_bold", 27 if rh >= 88 else 23)
    for row in duels:
        _reel_card(d, (RM, y, RW - RM, y + rh), theme, fill="#FFFFFF", radius=16)
        d.rounded_rectangle((RM, y, RM + 12, y + rh), radius=6, fill=_safe_color(row.get("team_color")))
        d.text((RM + 34, y + (rh - 30) / 2), _fit(d, str(row.get("team") or ""), f_team, 430), font=f_team, fill=ink)
        rhs = f"{_fmt_pos(row.get('winner_pos'))} {row.get('winner_code')}  vs  {_fmt_pos(row.get('loser_pos'))} {row.get('loser_code')}"
        d.text((RW - RM - 34 - _tw(d, rhs, f_vs), y + (rh - 30) / 2), rhs, font=f_vs, fill=ink)
        y += rh + 14
    return img


def _frame_lupa_insights(
    event: dict[str, Any],
    theme: dict[str, str],
    idx: int,
    total: int,
) -> Image.Image:
    lp = event.get("lupa") or {}
    insights = list(lp.get("insights") or [])
    stops = list(lp.get("fastest_stops") or [])
    pit_lbl = str(lp.get("pit_metric_label") or "Parada en cajón (s)")
    img, d = _reel_chrome(theme, str(event.get("kicker") or "FÓRMULA 1"), "LECTURA Y CAJÓN", idx, total)
    ink = theme.get("ink", "#14161A")
    muted = theme.get("muted", "#4B525C")
    accent = theme.get("accent", "#B81D24")
    surface = theme.get("surface", "#DCDFE4")

    y = _draw_title(d, theme, "Claves y paradas en cajón", "Lectura verificada del GP", y=184) + 8

    if insights:
        fb, fnum = _font("sans", 30), _font("mono_bold", 26)
        wrapped_list = [_wrap(d, str(t), fb, RIW - 130, 3) for t in insights[:4]]
        blocks_h = sum(max(56.0, len(lines) * 38.0) + 32.0 for lines in wrapped_list)
        card_bot = min(y + 42.0 + blocks_h, 1120.0)
        _reel_card(d, (RM, y, RW - RM, card_bot), theme, fill="#FFFFFF")
        iy = y + 32
        for i, lines in enumerate(wrapped_list, start=1):
            if iy + 48 > card_bot:
                break
            d.rounded_rectangle((RM + 30, iy + 2, RM + 72, iy + 44), radius=10, fill=accent)
            d.text((RM + 43, iy + 8), str(i), font=fnum, fill="#FFFFFF")
            for li, ln in enumerate(lines):
                if iy + li * 38 + 30 > card_bot:
                    break
                d.text((RM + 94, iy + li * 38), ln, font=fb, fill=ink)
            iy += max(56.0, len(lines) * 38.0) + 32.0
        y = card_bot + 30

    if stops and y + 180 <= CONTENT_BOT:
        card_bot = min(CONTENT_BOT, y + 76 + len(stops[:6]) * 78)
        _reel_card(d, (RM, y, RW - RM, card_bot), theme, fill="#FFFFFF")
        d.text((RM + 30, y + 24), pit_lbl.upper(), font=_font("sans_bold", 22), fill=muted)
        d.line((RM + 24, y + 64, RW - RM - 24, y + 64), fill=theme.get("rule", "#C4C9D1"), width=2)
        sy = y + 76
        f_r, f_m = _font("sans_bold", 27), _font("mono_bold", 27)
        for i, s in enumerate(stops[:6], start=1):
            if sy + 64 > card_bot:
                break
            if i > 1:
                d.line((RM + 24, sy - 6, RW - RM - 24, sy - 6), fill=surface, width=1)
            d.rectangle((RM + 30, sy + 14, RM + 40, sy + 56), fill=_safe_color(s.get("team_color")))
            meta = f"v.{s.get('lap')}   {float(s.get('duration_sec') or 0):.2f} s"
            mw = _tw(d, meta, f_m)
            d.text((RM + 58, sy + 18), _fit(d, f"{i}. {s.get('code')} · {s.get('team')}", f_r, RIW - 110 - mw), font=f_r, fill=ink)
            d.text((RW - RM - 32 - mw, sy + 18), meta, font=f_m, fill=accent if i == 1 else ink)
            sy += 76

    return img


def build_reel_frames(event: dict[str, Any]) -> list[Image.Image]:
    theme = get_theme(str(event.get("theme") or event.get("sport") or "f1"))
    block = str(event.get("block") or "")
    sessions = list(event.get("sessions") or [])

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
        for lbl, chunk in _split_balanced(res, max_per_frame=12):
            plan.append(("session_chunk", (sess, chunk, lbl)))

    if block == "lupa" and event.get("lupa"):
        lp = event["lupa"]
        strats = list(lp.get("strategies") or [])
        tlaps = int(lp.get("total_laps") or 1)
        for lbl, chunk in _split_balanced(strats, max_per_frame=12):
            plan.append(("strategy_chunk", (chunk, tlaps, lbl)))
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
    frames: list[Image.Image] = []
    for idx, (kind, payload) in enumerate(plan, start=1):
        if kind == "cover":
            frames.append(_frame_cover(event, theme, idx, total))
        elif kind == "grid_qualy":
            frames.append(_frame_starting_grid(event, payload, theme, idx, total, mode="qualy"))
        elif kind == "grid_race":
            frames.append(_frame_starting_grid(event, payload, theme, idx, total, mode="race_grid"))
        elif kind == "session_chunk":
            sess, chunk, lbl = payload
            frames.append(_frame_session_chunk(event, sess, chunk, lbl, theme, idx, total))
        elif kind == "strategy_chunk":
            chunk, tlaps, lbl = payload
            frames.append(_frame_strategy_chunk(event, chunk, tlaps, lbl, theme, idx, total))
        elif kind == "insights":
            frames.append(_frame_lupa_insights(event, theme, idx, total))
        elif kind == "spanish":
            frames.append(_frame_spanish(event, theme, idx, total))
        elif kind == "duels":
            frames.append(_frame_duels(event, theme, idx, total))
        elif kind == "standings":
            frames.append(_frame_standings(event, theme, idx, total))
    return frames


def render_motor_reel_mp4(
    event: dict[str, Any],
    out_path: Path,
    slide_duration: float = 4.2,
    fade_duration: float = 0.35,
) -> bool:
    if not shutil.which("ffmpeg"):
        print("  [SKIP] ffmpeg no está instalado; se omite reel.mp4 (carrusel 4:5 y HTML sí generados).")
        return False

    frames = build_reel_frames(event)
    if not frames:
        return False

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, float(slide_duration))
    fade = max(0.0, min(float(fade_duration), dur * 0.4))

    with tempfile.TemporaryDirectory(prefix="el_acta_motor_reel_") as tmp_dir:
        tmp = Path(tmp_dir)
        paths: list[Path] = []
        for i, im in enumerate(frames, start=1):
            p = tmp / f"frame_{i:02d}.png"
            im.convert("RGB").save(p, format="PNG")
            paths.append(p)

        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        for p in paths:
            cmd.extend(["-loop", "1", "-t", f"{dur:.3f}", "-i", str(p)])

        norm_parts = [f"[{i}:v]fps=30,format=yuv420p,setsar=1[s{i}]" for i in range(len(paths))]

        if len(paths) == 1:
            fc = "[0:v]fps=30,format=yuv420p,setsar=1[finalv]"
        elif fade <= 0.0:
            ins = "".join(f"[s{i}]" for i in range(len(paths)))
            fc = ";".join(norm_parts) + f";{ins}concat=n={len(paths)}:v=1:a=0[finalv]"
        else:
            xf_parts: list[str] = []
            prev = "[s0]"
            step = dur - fade
            for i in range(1, len(paths)):
                out_lbl = "[finalv]" if i == len(paths) - 1 else f"[v{i}]"
                xf_parts.append(
                    f"{prev}[s{i}]xfade=transition=fade:duration={fade:.3f}:offset={step * i:.3f}{out_lbl}"
                )
                prev = out_lbl
            fc = ";".join(norm_parts + xf_parts)

        cmd.extend([
            "-filter_complex", fc,
            "-map", "[finalv]",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "21",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            str(out_path),
        ])
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Error generando reel MP4 con ffmpeg: {proc.stderr.strip()}")
        return True
