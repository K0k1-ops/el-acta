from __future__ import annotations

import html
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from core.config import (
    BRAND_NAME,
    NBA_CREDITS_PATH,
    NBA_HEADSHOTS_DIR,
    NBA_MEDIA_DIR,
    PALETTE,
    PHOTO_MODE,
)

W, H = 1080, 1350
MARGIN = 56
INNER_W = W - MARGIN * 2

MESES_CORTOS = ["", "ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC"]
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]

FONT_CANDIDATES = {
    "serif_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSerif-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifBold.ttf",
    ],
    "serif_italic": [
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSerifItalic.ttf",
    ],
    "sans": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    ],
    "sans_bold": [
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    ],
    "mono": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    ],
    "mono_bold": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    ],
}

_FONT_PATH_CACHE: dict[str, str | None] = {}
_FONT_OBJ_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _get_font(kind: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    if kind not in _FONT_PATH_CACHE:
        found = None
        for p in FONT_CANDIDATES.get(kind, []):
            if Path(p).exists():
                found = p
                break
        _FONT_PATH_CACHE[kind] = found
    key = (kind, size)
    if key not in _FONT_OBJ_CACHE:
        fp = _FONT_PATH_CACHE[kind]
        if fp:
            _FONT_OBJ_CACHE[key] = ImageFont.truetype(fp, size=size)
        else:
            _FONT_OBJ_CACHE[key] = ImageFont.load_default()
    return _FONT_OBJ_CACHE[key]


def _hex(name: str) -> str:
    return PALETTE[name]


def _pct(val) -> str:
    try:
        return f"{float(val):.1f}%".replace(".", ",")
    except Exception:
        return "0,0%"


def _pm(val) -> tuple[str, str]:
    try:
        n = int(val)
    except Exception:
        return "0", _hex("muted")
    if n > 0:
        return f"+{n}", _hex("positive")
    if n < 0:
        return f"−{abs(n)}", _hex("accent")
    return "0", _hex("muted")


def _fecha_corta(iso_date: str) -> str:
    try:
        y, m, d = iso_date.split("-")
        return f"{int(d)} {MESES_CORTOS[int(m)]} {y}"
    except Exception:
        return iso_date


def _fecha_larga(iso_date: str) -> str:
    try:
        y, m, d = iso_date.split("-")
        return f"{int(d)} de {MESES_ES[int(m)]} de {y}"
    except Exception:
        return iso_date


def _short_name(p: dict) -> str:
    if p.get("short_name"):
        return str(p["short_name"])
    parts = str(p.get("name") or "").split()
    if len(parts) <= 1:
        return str(p.get("name") or "")
    return f"{parts[0][0]}. {' '.join(parts[1:])}"


def _load_credits() -> dict:
    if not NBA_CREDITS_PATH.exists():
        return {}
    try:
        data = json.loads(NBA_CREDITS_PATH.read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if not k.startswith("_") and k != "ejemplo_ignorado"}
    except Exception:
        return {}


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
    if img.mode != "RGBA":
        return img
    bbox = img.getchannel("A").getbbox()
    if bbox and (bbox[2] - bbox[0]) >= 40 and (bbox[3] - bbox[1]) >= 40:
        return img.crop(bbox)
    return img


def _find_image_path(person_id: int, credits: dict, team: str = "", name: str = "") -> Path | None:
    if PHOTO_MODE == "dorsal" or (not person_id and not name):
        return None
    try:
        from sports.nba.player_library import resolve_player_photo
        hit = resolve_player_photo(name=name, team=team, nba_person_id=person_id, allow_network=False)
        lp = Path(hit["path"]) if hit.get("path") else None
        if lp and lp.is_file() and lp.stat().st_size > 2000:
            return lp
    except Exception:
        pass
    if person_id:
        p = NBA_HEADSHOTS_DIR / f"{person_id}.png"
        if p.exists() and p.stat().st_size > 2000:
            return p
    info = credits.get(str(person_id)) if person_id else None
    if isinstance(info, dict) and info.get("file"):
        p = NBA_MEDIA_DIR / "players" / info["file"]
        return p if p.exists() else None
    return None


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    if draw.textlength(text, font=font) <= max_w:
        return text
    ell = "…"
    trimmed = text
    while trimmed and draw.textlength(trimmed + ell, font=font) > max_w:
        trimmed = trimmed[:-1].rstrip()
    return (trimmed + ell) if trimmed else ell


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int, max_lines: int = 2) -> list[str]:
    words = text.split()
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
            if len(lines) == max_lines - 1:
                break
    used = sum(len(ln.split()) for ln in lines)
    rest = " ".join(words[used:])
    if rest:
        lines.append(_fit_text(draw, rest, font, max_w))
    return lines[:max_lines]


def _draw_centered(draw: ImageDraw.ImageDraw, cx: int, y: int, text: str, font, fill: str) -> None:
    w = draw.textlength(text, font=font)
    draw.text((cx - w / 2, y), text, font=font, fill=fill)


def _draw_dashed_line(draw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, fill: str, width: int = 2, dash: int = 10, gap: int = 7) -> None:
    dx, dy = x1 - x0, y1 - y0
    dist = math.hypot(dx, dy)
    if dist == 0:
        return
    ux, uy = dx / dist, dy / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line(
            (x0 + ux * pos, y0 + uy * pos, x0 + ux * end, y0 + uy * end),
            fill=fill,
            width=width,
        )
        pos += dash + gap


def _draw_triangle(draw: ImageDraw.ImageDraw, cx: int, cy: int, size: int, up: bool, fill: str) -> None:
    h = size * 0.85
    if up:
        pts = [(cx, cy - h / 2), (cx - size / 2, cy + h / 2), (cx + size / 2, cy + h / 2)]
    else:
        pts = [(cx, cy + h / 2), (cx - size / 2, cy - h / 2), (cx + size / 2, cy - h / 2)]
    draw.polygon(pts, fill=fill)


def _make_avatar(person_id: int, jersey: str, size: int, border_color: str, border_w: int, credits: dict, team: str = "", name: str = "") -> Image.Image:
    ss = 2
    S = size * ss
    out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    bg = Image.new("RGBA", (S, S), (232, 224, 207, 255))
    img_path = _find_image_path(person_id, credits, team=team, name=name)

    if img_path:
        try:
            with Image.open(img_path) as raw_im:
                src = raw_im.convert("RGBA")
            if _is_cutout_rgba(src):
                src = _trim_cutout(src)
                sw, sh = src.size
                scale = min(S / max(1, sw), S / max(1, sh)) * 1.06
                nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
                resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
                bg.paste(resized, ((S - nw) // 2, S - nh), resized)
            else:
                sw, sh = src.size
                scale = max(S / max(1, sw), S / max(1, sh)) * 1.08
                nw, nh = max(1, int(sw * scale)), max(1, int(sh * scale))
                resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
                bg.paste(resized, ((S - nw) // 2, int((S - nh) * 0.16)), resized)
        except Exception:
            img_path = None

    if not img_path:
        bg = Image.new("RGBA", (S, S), (26, 25, 23, 255))
        d = ImageDraw.Draw(bg)
        label = f"#{jersey or '·'}"
        f = _get_font("serif_bold", int(S * 0.36))
        bbox = d.textbbox((0, 0), label, font=f)
        tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
        d.text(((S - tw) / 2, (S - th) / 2 - bbox[1] * 0.6), label, font=f, fill=_hex("paper"))

    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((0, 0, S - 1, S - 1), fill=255)
    out.paste(bg, (0, 0), mask)

    od = ImageDraw.Draw(out)
    bw = max(2, border_w * ss)
    od.ellipse((bw // 2, bw // 2, S - 1 - bw // 2, S - 1 - bw // 2), outline=border_color, width=bw)
    return out.resize((size, size), Image.Resampling.LANCZOS)


def _paste_portrait_frame(canvas: Image.Image, box: tuple[int, int, int, int], person_id: int, team: str, jersey: str, credits: dict, name: str = "") -> None:
    x0, y0, x1, y1 = box
    fw, fh = x1 - x0, y1 - y0
    frame = Image.new("RGB", (fw, fh), _hex("surface"))
    fd = ImageDraw.Draw(frame)
    # Degradado vertical suave en papel crema
    for row in range(fh):
        t = row / max(1, fh - 1)
        r = int(239 - t * 14)
        g = int(233 - t * 15)
        b = int(220 - t * 19)
        fd.line((0, row, fw, row), fill=(r, g, b))

    img_path = _find_image_path(person_id, credits, team=team, name=name)
    if img_path:
        try:
            with Image.open(img_path) as raw_im:
                src = raw_im.convert("RGBA")
            if _is_cutout_rgba(src):
                src = _trim_cutout(src)
                scale = min((fw * 0.96) / max(1, src.width), (fh * 0.94) / max(1, src.height))
                nw, nh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
                resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
                frame.paste(resized, ((fw - nw) // 2, fh - nh - 8), resized)
            else:
                fitted = ImageOps.fit(src, (fw, fh), method=Image.Resampling.LANCZOS, centering=(0.5, 0.2))
                frame.paste(fitted, (0, 0), fitted)
        except Exception:
            img_path = None

    if not img_path:
        fd.rectangle((0, 0, fw, fh), fill=_hex("ink"))
        ft = _get_font("sans_bold", 26)
        fn = _get_font("serif_bold", 112)
        _draw_centered(fd, fw // 2, fh // 2 - 78, team, ft, "#BFB7A8")
        _draw_centered(fd, fw // 2, fh // 2 - 36, f"#{jersey or '·'}", fn, _hex("paper"))

    fd.rectangle((0, 0, fw - 1, fh - 1), outline=_hex("rule"), width=2)
    fd.rectangle((0, fh - 8, fw, fh), fill=_hex("accent"))
    canvas.paste(frame, (x0, y0))


def _base_slide(edition: dict, slide_idx: int, total_slides: int, is_cover: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), _hex("paper"))
    draw = ImageDraw.Draw(img)

    if not is_cover:
        draw.rectangle((MARGIN, 44, W - MARGIN, 48), fill=_hex("ink"))
        f_brand = _get_font("serif_bold", 26)
        f_date = _get_font("mono_bold", 20)
        draw.text((MARGIN, 59), f"{BRAND_NAME.upper()} · NBA", font=f_brand, fill=_hex("ink"))
        d_txt = _fecha_corta(edition.get("slate_date", ""))
        dw = draw.textlength(d_txt, font=f_date)
        draw.text((W - MARGIN - dw, 63), d_txt, font=f_date, fill=_hex("muted"))
        draw.line((MARGIN, 100, W - MARGIN, 100), fill=_hex("rule"), width=2)

    # Pie común
    draw.line((MARGIN, 1262, W - MARGIN, 1262), fill=_hex("rule"), width=2)
    f_foot = _get_font("sans", 20)
    f_pg = _get_font("mono_bold", 21)
    foot_left = "Datos oficiales NBA · Lectura fría"
    draw.text((MARGIN, 1278), foot_left, font=f_foot, fill=_hex("muted"))
    pg_txt = f"{slide_idx:02d} / {total_slides:02d}"
    pw = draw.textlength(pg_txt, font=f_pg)
    draw.text((W - MARGIN - pw, 1278), pg_txt, font=f_pg, fill=_hex("ink"))
    return img, draw


def _render_cover(edition: dict, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total, is_cover=True)
    games = edition.get("games") or []
    mvp = edition.get("mvp")

    # Cabecera editorial
    draw.rectangle((MARGIN, 66, W - MARGIN, 72), fill=_hex("ink"))
    _draw_centered(draw, W // 2, 92, f"EDICIÓN NBA · {_fecha_corta(edition.get('slate_date', ''))}", _get_font("sans_bold", 22), _hex("muted"))
    _draw_centered(draw, W // 2, 130, BRAND_NAME.upper(), _get_font("serif_bold", 96), _hex("ink"))
    _draw_centered(draw, W // 2, 246, "Datos verificados, lectura fría y cero ruido.", _get_font("serif_italic", 27), _hex("muted"))
    draw.line((MARGIN, 298, W - MARGIN, 298), fill=_hex("ink"), width=2)

    # Tarjeta portada
    draw.rectangle((MARGIN, 336, W - MARGIN, 1138), fill=_hex("card"), outline=_hex("rule"), width=2)
    draw.rectangle((MARGIN, 336, W - MARGIN, 344), fill=_hex("accent"))

    draw.text((MARGIN + 42, 378), f"RESUMEN DE LA JORNADA · {len(games)} PARTIDOS", font=_get_font("sans_bold", 22), fill=_hex("accent"))
    title_lines = _wrap_text(draw, f"Lo que dejó la noche del {_fecha_larga(edition.get('slate_date', ''))}", _get_font("serif_bold", 48), INNER_W - 84, max_lines=2)
    ty = 418
    for ln in title_lines:
        draw.text((MARGIN + 42, ty), ln, font=_get_font("serif_bold", 48), fill=_hex("ink"))
        ty += 58

    if mvp:
        # Retrato grande + resumen MVP
        _paste_portrait_frame(img, (MARGIN + 42, 570, MARGIN + 432, 960), mvp["person_id"], mvp["team"], str(mvp.get("jersey") or ""), credits, name=str(mvp.get("name") or ""))
        rx = MARGIN + 470
        rw = W - MARGIN - 42 - rx
        draw.text((rx, 596), "MVP GANADOR", font=_get_font("sans_bold", 22), fill=_hex("accent"))
        m_lines = _wrap_text(draw, mvp["name"], _get_font("serif_bold", 48), rw, max_lines=2)
        my = 632
        for ln in m_lines:
            draw.text((rx, my), ln, font=_get_font("serif_bold", 48), fill=_hex("ink"))
            my += 54
        draw.text((rx, my + 8), f"{mvp['team']} · Victoria {mvp['score_line']} vs {mvp['opp']}", font=_get_font("sans_bold", 22), fill=_hex("muted"))
        stat_y = my + 60
        draw.line((rx, stat_y, rx + rw, stat_y), fill=_hex("rule"), width=2)
        draw.text((rx, stat_y + 18), f"{mvp['pts']} PTS · {mvp['reb']} REB · {mvp['ast']} AST", font=_get_font("mono_bold", 27), fill=_hex("ink"))
        pm_txt, pm_col = _pm(mvp.get("plus_minus", 0))
        draw.text((rx, stat_y + 62), f"{_pct(mvp.get('fg_pct', 0))} TC · 3P {mvp.get('tp', '0/0')}", font=_get_font("mono", 23), fill=_hex("muted"))
        draw.text((rx, stat_y + 98), f"Balance en pista: {pm_txt}", font=_get_font("mono_bold", 23), fill=pm_col)

    # Fila rápida de marcadores
    chip_y = 1004
    draw.line((MARGIN + 42, chip_y - 16, W - MARGIN - 42, chip_y - 16), fill=_hex("rule"), width=1)
    chips = [f"{g['away']} {g['away_score']}-{g['home_score']} {g['home']}" for g in games[:4]]
    if len(games) > 4:
        chips.append(f"+{len(games) - 4} más")
    cx = MARGIN + 42
    fc = _get_font("mono_bold", 19)
    for ch in chips:
        cw = int(draw.textlength(ch, font=fc)) + 26
        if cx + cw > W - MARGIN - 42:
            break
        draw.rectangle((cx, chip_y, cx + cw, chip_y + 44), fill=_hex("surface"), outline=_hex("rule"), width=1)
        draw.text((cx + 13, chip_y + 11), ch, font=fc, fill=_hex("ink"))
        cx += cw + 12

    draw.text((MARGIN + 42, 1076), "Quinteto en pista · 6 líderes · Duelos 2 vs 2 · Tabla y agenda", font=_get_font("sans", 22), fill=_hex("muted"))

    # CTA desliza con flecha vectorial
    cta_y = 1178
    cta_txt = "DESLIZA PARA VER LA JORNADA"
    f_cta = _get_font("sans_bold", 22)
    ctaw = draw.textlength(cta_txt, font=f_cta)
    sx = (W - ctaw - 40) / 2
    draw.text((sx, cta_y), cta_txt, font=f_cta, fill=_hex("ink"))
    ax = sx + ctaw + 14
    ay = cta_y + 13
    draw.line((ax, ay, ax + 24, ay), fill=_hex("accent"), width=4)
    draw.polygon([(ax + 24, ay - 8), (ax + 36, ay), (ax + 24, ay + 8)], fill=_hex("accent"))
    return img


def _render_mvp(edition: dict, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    mvp = edition.get("mvp")
    ru = edition.get("runner_up")
    draw.text((MARGIN, 130), "MVP DE LA JORNADA · SOLO GANADORES", font=_get_font("sans_bold", 24), fill=_hex("accent"))

    if not mvp:
        _draw_centered(draw, W // 2, 560, "Sin datos de MVP disponibles.", _get_font("serif_bold", 38), _hex("muted"))
        return img

    # Tarjeta principal
    draw.rectangle((MARGIN, 184, W - MARGIN, 1002), fill=_hex("card"), outline=_hex("rule"), width=2)
    _paste_portrait_frame(img, (MARGIN + 34, 218, MARGIN + 374, 568), mvp["person_id"], mvp["team"], str(mvp.get("jersey") or ""), credits, name=str(mvp.get("name") or ""))

    tx = MARGIN + 412
    tw = W - MARGIN - 34 - tx
    draw.text((tx, 234), f"{mvp['team']} · VICTORIA {mvp['score_line']} VS {mvp['opp']}", font=_get_font("sans_bold", 22), fill=_hex("accent"))
    draw.text((tx, 268), f"{mvp['minutes']} MIN EN PISTA", font=_get_font("mono", 20), fill=_hex("muted"))

    # Nombre ajustado
    n_font = _get_font("serif_bold", 58)
    name_lines = _wrap_text(draw, mvp["name"], n_font, tw, max_lines=2)
    ny = 324
    for ln in name_lines:
        draw.text((tx, ny), ln, font=n_font, fill=_hex("ink"))
        ny += 64

    badge_y = ny + 26
    pm_txt, pm_col = _pm(mvp.get("plus_minus", 0))
    draw.rectangle((tx, badge_y, tx + 220, badge_y + 48), fill=_hex("ink"))
    _draw_centered(draw, tx + 110, badge_y + 11, f"EQUIPO {mvp['team']} · G", _get_font("mono_bold", 20), _hex("paper"))

    # 6 cajas de stats (3x2)
    stats = [
        ("PTS", str(mvp["pts"]), _hex("ink")),
        ("REB", str(mvp["reb"]), _hex("ink")),
        ("AST", str(mvp["ast"]), _hex("ink")),
        ("% TC", _pct(mvp.get("fg_pct", 0)), _hex("ink")),
        ("3P", str(mvp.get("tp", "0/0")), _hex("ink")),
        ("+/−", pm_txt, pm_col),
    ]
    gx0, gy0 = MARGIN + 34, 608
    cw, ch, gap = 286, 134, 21
    f_val = _get_font("mono_bold", 52)
    f_lbl = _get_font("sans_bold", 19)
    for i, (lbl, val, col) in enumerate(stats):
        r, c = divmod(i, 3)
        bx0 = gx0 + c * (cw + gap)
        by0 = gy0 + r * (ch + gap)
        draw.rectangle((bx0, by0, bx0 + cw, by0 + ch), fill=_hex("paper"), outline=_hex("rule"), width=2)
        _draw_centered(draw, bx0 + cw // 2, by0 + 22, val, f_val, col)
        _draw_centered(draw, bx0 + cw // 2, by0 + 92, lbl, f_lbl, _hex("muted"))

    # Línea secundaria
    extra_y = 924
    draw.line((MARGIN + 34, extra_y - 12, W - MARGIN - 34, extra_y - 12), fill=_hex("rule"), width=1)
    extra_txt = (
        f"TC {mvp.get('fg', '0/0')}   ·   TL {mvp.get('ft', '0/0')}   ·   "
        f"ROB {mvp.get('stl', 0)}   ·   TAP {mvp.get('blk', 0)}   ·   PÉR {mvp.get('tov', 0)}"
    )
    _draw_centered(draw, W // 2, extra_y + 10, extra_txt, _get_font("mono_bold", 22), _hex("muted"))

    # Se quedó cerca
    if ru:
        ry0, ry1 = 1038, 1200
        draw.rectangle((MARGIN, ry0, W - MARGIN, ry1), fill=_hex("surface"), outline=_hex("rule"), width=2)
        av = _make_avatar(ru["person_id"], str(ru.get("jersey") or ""), 98, _hex("ink"), 2, credits, team=str(ru.get("team") or ""), name=str(ru.get("name") or ""))
        img.paste(av, (MARGIN + 28, ry0 + 32), av)
        rx = MARGIN + 150
        draw.text((rx, ry0 + 28), "SE QUEDÓ CERCA (GANADOR)", font=_get_font("sans_bold", 19), fill=_hex("accent"))
        draw.text((rx, ry0 + 58), _fit_text(draw, f"{ru['name']} ({ru['team']})", _get_font("serif_bold", 34), W - MARGIN - rx - 24), font=_get_font("serif_bold", 34), fill=_hex("ink"))
        r_pm, _ = _pm(ru.get("plus_minus", 0))
        r_line = f"{ru['pts']} pts · {ru['reb']} reb · {ru['ast']} ast · {_pct(ru.get('fg_pct', 0))} TC · 3P {ru.get('tp', '0/0')} · {r_pm}"
        draw.text((rx, ry0 + 106), _fit_text(draw, r_line, _get_font("mono", 22), W - MARGIN - rx - 24), font=_get_font("mono", 22), fill=_hex("muted"))

    return img


def _render_court(edition: dict, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    draw.text((MARGIN, 130), "QUINTETO IDEAL DE LA JORNADA", font=_get_font("sans_bold", 24), fill=_hex("accent"))

    cx0, cy0, cx1, cy1 = MARGIN, 178, W - MARGIN, 1106
    mid_x = (cx0 + cx1) // 2
    line_col = _hex("court_line")

    # Media pista vectorial
    draw.rectangle((cx0, cy0, cx1, cy1), fill=_hex("court"), outline=line_col, width=4)
    # Pintura
    draw.rectangle((mid_x - 165, cy0, mid_x + 165, cy0 + 340), fill=_hex("paint"), outline=line_col, width=3)
    # Tiro libre
    draw.ellipse((mid_x - 94, cy0 + 246, mid_x + 94, cy0 + 434), outline=line_col, width=3)
    # Arco de tres puntos
    draw.line((mid_x - 404, cy0, mid_x - 404, cy0 + 215), fill=line_col, width=3)
    draw.line((mid_x + 404, cy0, mid_x + 404, cy0 + 215), fill=line_col, width=3)
    draw.arc((mid_x - 404, cy0 - 189, mid_x + 404, cy0 + 619), start=0, end=180, fill=line_col, width=3)
    # Zona restringida
    draw.arc((mid_x - 52, cy0 + 18, mid_x + 52, cy0 + 114), start=0, end=180, fill=line_col, width=3)
    # Tablero y aro
    draw.line((mid_x - 56, cy0 + 34, mid_x + 56, cy0 + 34), fill=_hex("ink"), width=6)
    draw.ellipse((mid_x - 15, cy0 + 42, mid_x + 15, cy0 + 72), outline=_hex("accent"), width=5)
    # Media cancha inferior
    draw.arc((mid_x - 102, cy1 - 102, mid_x + 102, cy1 + 102), start=180, end=360, fill=line_col, width=3)

    quinteto = edition.get("quinteto") or []
    mvp_id = (edition.get("mvp") or {}).get("person_id")

    guards = [p for p in quinteto if p.get("slot") == "G"]
    forwards = [p for p in quinteto if p.get("slot") == "F"]
    centers = [p for p in quinteto if p.get("slot") == "C"]

    positions = [
        ("C", mid_x, 386),
        ("F1", 202, 668),
        ("F2", 878, 668),
        ("G1", 352, 952),
        ("G2", 728, 952),
    ]
    assigned: list[tuple[int, int, dict]] = []
    used: set[int] = set()
    slot_map = {
        "C": centers[:1],
        "F1": forwards[:1],
        "F2": forwards[1:2],
        "G1": guards[:1],
        "G2": guards[1:2],
    }
    for key, px, py in positions:
        lst = slot_map[key]
        if lst:
            assigned.append((px, py, lst[0]))
            used.add(lst[0]["person_id"])
    # Relleno defensivo si alguna posición faltara
    for p in quinteto:
        if p["person_id"] in used:
            continue
        taken = {(x, y) for x, y, _ in assigned}
        for _, px, py in positions:
            if (px, py) not in taken:
                assigned.append((px, py, p))
                used.add(p["person_id"])
                break

    nw, nh = 264, 218
    for px, py, p in assigned:
        x0, y0 = px - nw // 2, py - nh // 2
        x1, y1 = x0 + nw, y0 + nh
        is_mvp = mvp_id is not None and p["person_id"] == mvp_id
        border = _hex("accent") if is_mvp else _hex("rule")
        top_bar = _hex("accent") if is_mvp else _hex("ink")
        # Sombra sutil
        draw.rectangle((x0 + 4, y0 + 5, x1 + 4, y1 + 5), fill="#D8CFB9")
        draw.rectangle((x0, y0, x1, y1), fill=_hex("card"), outline=border, width=3 if is_mvp else 2)
        draw.rectangle((x0, y0, x1, y0 + 7), fill=top_bar)

        if is_mvp:
            draw.rectangle((x1 - 62, y0 - 12, x1 - 8, y0 + 14), fill=_hex("accent"))
            _draw_centered(draw, x1 - 35, y0 - 9, "MVP", _get_font("sans_bold", 15), _hex("paper"))

        av = _make_avatar(p["person_id"], str(p.get("jersey") or ""), 84, top_bar, 3, credits, team=str(p.get("team") or ""), name=str(p.get("name") or ""))
        img.paste(av, (px - 42, y0 + 15), av)

        flex = "*" if p.get("slot_flex") else ""
        _draw_centered(draw, px, y0 + 106, f"{p['slot']}{flex} · {p['team']}", _get_font("sans_bold", 16), _hex("accent"))
        _draw_centered(draw, px, y0 + 128, _fit_text(draw, _short_name(p), _get_font("serif_bold", 23), nw - 18), _get_font("serif_bold", 23), _hex("ink"))
        _draw_centered(draw, px, y0 + 160, f"{p['pts']}p · {p['reb']}r · {p['ast']}a", _get_font("mono_bold", 20), _hex("ink"))
        pm_txt, pm_col = _pm(p.get("plus_minus", 0))
        sub_l = f"{_pct(p.get('fg_pct', 0))} TC · "
        f_sub = _get_font("mono", 16)
        w1 = draw.textlength(sub_l, font=f_sub)
        w2 = draw.textlength(pm_txt, font=_get_font("mono_bold", 16))
        sx = px - (w1 + w2) / 2
        draw.text((sx, y0 + 188), sub_l, font=f_sub, fill=_hex("muted"))
        draw.text((sx + w1, y0 + 188), pm_txt, font=_get_font("mono_bold", 16), fill=pm_col)

    draw.text((MARGIN, 1132), "Aro y borde carmesí: MVP de la jornada (equipo ganador).", font=_get_font("sans", 22), fill=_hex("ink"))
    draw.text((MARGIN, 1168), "Puestos con (*) completados por flexibilidad posicional.", font=_get_font("sans", 20), fill=_hex("muted"))
    return img


def _render_signals(edition: dict, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    draw.text((MARGIN, 130), "SEÑALES FRÍAS · LÍDERES DE LA NOCHE", font=_get_font("sans_bold", 24), fill=_hex("accent"))
    signals = (edition.get("signals") or [])[:6]

    cw, ch, gap_x, gap_y = 472, 314, 24, 26
    gx0, gy0 = MARGIN, 190

    for i, s in enumerate(signals):
        r, c = divmod(i, 2)
        x0 = gx0 + c * (cw + gap_x)
        y0 = gy0 + r * (ch + gap_y)
        x1, y1 = x0 + cw, y0 + ch
        draw.rectangle((x0, y0, x1, y1), fill=_hex("card"), outline=_hex("rule"), width=2)
        draw.rectangle((x0, y0, x1, y0 + 7), fill=_hex("ink"))

        draw.text((x0 + 24, y0 + 26), s["tag"].upper(), font=_get_font("sans_bold", 19), fill=_hex("accent"))
        f_hero = _get_font("serif_bold", 70)
        hero = str(s["hero"])
        draw.text((x0 + 24, y0 + 54), hero, font=f_hero, fill=_hex("ink"))
        hw = draw.textlength(hero, font=f_hero)
        sub_hero = str(s["hero_sub"])
        if hw + 24 + draw.textlength(sub_hero, font=_get_font("sans_bold", 19)) < cw - 135:
            draw.text((x0 + 34 + hw, y0 + 98), sub_hero, font=_get_font("sans_bold", 19), fill=_hex("muted"))
        else:
            draw.text((x0 + 24, y0 + 132), sub_hero, font=_get_font("sans_bold", 18), fill=_hex("muted"))

        av = _make_avatar(int(s.get("person_id") or 0), str(s.get("jersey") or ""), 98, _hex("rule"), 2, credits, team=str(s.get("team") or ""), name=str(s.get("title") or ""))
        img.paste(av, (x1 - 122, y0 + 28), av)

        name_y = y0 + 166
        draw.text((x0 + 24, name_y), _fit_text(draw, s["title"], _get_font("serif_bold", 28), cw - 48), font=_get_font("serif_bold", 28), fill=_hex("ink"))
        sub_lines = _wrap_text(draw, s["subtitle"], _get_font("sans", 19), cw - 48, max_lines=2)
        sy = name_y + 38
        for ln in sub_lines:
            draw.text((x0 + 24, sy), ln, font=_get_font("sans", 19), fill=_hex("muted"))
            sy += 24

        # Barra proporcional
        bx0, by0, bx1, by1 = x0 + 24, y1 - 36, x1 - 24, y1 - 20
        draw.rectangle((bx0, by0, bx1, by1), fill=_hex("surface"), outline=_hex("rule"), width=1)
        pct = max(0.1, min(1.0, float(s.get("bar_pct") or 50) / 100.0))
        fill_x1 = bx0 + int((bx1 - bx0) * pct)
        draw.rectangle((bx0, by0, fill_x1, by1), fill=_hex("accent"))

    draw.text((MARGIN, 1200), "Mejor triplista con mínimo 5 intentos (respaldo a 3 si ningún jugador alcanza 5).", font=_get_font("sans", 20), fill=_hex("muted"))
    return img


def _render_games_chunk(edition: dict, games_chunk: list[dict], chunk_i: int, chunk_total: int, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    suffix = f" ({chunk_i}/{chunk_total})" if chunk_total > 1 else ""
    draw.text((MARGIN, 130), f"MARCADORES Y DUELO 2 VS 2{suffix}", font=_get_font("sans_bold", 24), fill=_hex("accent"))

    n = len(games_chunk)
    gap = 18
    avail_h = 1030
    card_h = min(232, (avail_h - gap * (n - 1)) // max(1, n))
    head_h = 46
    y_cur = 186

    for g in games_chunk:
        x0, x1 = MARGIN, W - MARGIN
        y0, y1 = y_cur, y_cur + card_h
        draw.rectangle((x0, y0, x1, y1), fill=_hex("card"), outline=_hex("rule"), width=2)
        draw.rectangle((x0, y0, x1, y0 + head_h), fill=_hex("surface"), outline=_hex("rule"), width=1)

        a_win = g["away_score"] > g["home_score"]
        h_win = g["home_score"] > g["away_score"]
        a_col = _hex("ink") if a_win else _hex("muted")
        h_col = _hex("ink") if h_win else _hex("muted")

        draw.text((x0 + 24, y0 + 10), f"{g['away']}  {g['away_score']}", font=_get_font("serif_bold", 28), fill=a_col)
        _draw_centered(draw, W // 2, y0 + 14, "FINAL", _get_font("sans_bold", 16), _hex("muted"))
        draw.rectangle((W // 2 - 42, y0 + 10, W // 2 + 42, y0 + 36), outline=_hex("rule"), width=1)
        h_txt = f"{g['home_score']}  {g['home']}"
        hw = draw.textlength(h_txt, font=_get_font("serif_bold", 28))
        draw.text((x1 - 24 - hw, y0 + 10), h_txt, font=_get_font("serif_bold", 28), fill=h_col)

        a_top = g.get("away_top2") or []
        h_top = g.get("home_top2") or []
        rows_cnt = max(1, max(len(a_top), len(h_top)))
        row_h = (card_h - head_h) // rows_cnt
        av_size = min(56, max(42, row_h - 18))

        for r_i in range(rows_cnt):
            ry0 = y0 + head_h + r_i * row_h
            ry_mid = ry0 + row_h // 2
            if r_i > 0:
                _draw_dashed_line(draw, x0 + 18, ry0, x1 - 18, ry0, _hex("rule"), width=1)
            _draw_centered(draw, W // 2, ry_mid - 9, "VS", _get_font("sans_bold", 15), _hex("muted"))

            lp = a_top[r_i] if r_i < len(a_top) else None
            rp = h_top[r_i] if r_i < len(h_top) else None

            if lp:
                av = _make_avatar(lp["person_id"], str(lp.get("jersey") or ""), av_size, _hex("rule"), 1, credits, team=str(lp.get("team") or ""), name=str(lp.get("name") or ""))
                img.paste(av, (x0 + 20, ry_mid - av_size // 2), av)
                lx = x0 + 34 + av_size
                l_max = W // 2 - 28 - lx
                draw.text((lx, ry_mid - 28), _fit_text(draw, _short_name(lp), _get_font("sans_bold", 20), l_max), font=_get_font("sans_bold", 20), fill=_hex("ink"))
                draw.text((lx, ry_mid - 2), f"{lp['pts']}p · {lp['reb']}r · {lp['ast']}a", font=_get_font("mono_bold", 18), fill=_hex("ink"))
                l_pm, l_pm_col = _pm(lp.get("plus_minus", 0))
                meta_l = f"{_pct(lp.get('fg_pct', 0))} TC · 3P {lp.get('tp', '0/0')} · "
                f_m = _get_font("mono", 15)
                draw.text((lx, ry_mid + 20), _fit_text(draw, meta_l, f_m, l_max - 42), font=f_m, fill=_hex("muted"))
                mw = draw.textlength(_fit_text(draw, meta_l, f_m, l_max - 42), font=f_m)
                draw.text((lx + mw, ry_mid + 20), l_pm, font=_get_font("mono_bold", 15), fill=l_pm_col)

            if rp:
                av = _make_avatar(rp["person_id"], str(rp.get("jersey") or ""), av_size, _hex("rule"), 1, credits, team=str(rp.get("team") or ""), name=str(rp.get("name") or ""))
                img.paste(av, (x1 - 20 - av_size, ry_mid - av_size // 2), av)
                rx_end = x1 - 34 - av_size
                r_max = rx_end - (W // 2 + 28)
                rn = _fit_text(draw, _short_name(rp), _get_font("sans_bold", 20), r_max)
                draw.text((rx_end - draw.textlength(rn, font=_get_font("sans_bold", 20)), ry_mid - 28), rn, font=_get_font("sans_bold", 20), fill=_hex("ink"))
                rmain = f"{rp['pts']}p · {rp['reb']}r · {rp['ast']}a"
                draw.text((rx_end - draw.textlength(rmain, font=_get_font("mono_bold", 18)), ry_mid - 2), rmain, font=_get_font("mono_bold", 18), fill=_hex("ink"))
                r_pm, r_pm_col = _pm(rp.get("plus_minus", 0))
                f_m = _get_font("mono", 15)
                f_mb = _get_font("mono_bold", 15)
                pm_w = draw.textlength(r_pm, font=f_mb)
                rmeta = _fit_text(draw, f"{_pct(rp.get('fg_pct', 0))} TC · 3P {rp.get('tp', '0/0')} · ", f_m, r_max - pm_w - 2)
                mw = draw.textlength(rmeta, font=f_m)
                draw.text((rx_end - pm_w, ry_mid + 20), r_pm, font=f_mb, fill=r_pm_col)
                draw.text((rx_end - pm_w - mw, ry_mid + 20), rmeta, font=f_m, fill=_hex("muted"))

        y_cur += card_h + gap

    return img


def _render_standings_and_agenda(edition: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    draw.text((MARGIN, 130), "PULSO DE LA LIGA · TOP 10 Y PLAY-IN", font=_get_font("sans_bold", 24), fill=_hex("accent"))
    standings = edition.get("standings") or {"east": [], "west": []}
    upcoming = edition.get("upcoming_cet") or []

    records_map = {
        r["tricode"]: f"{r['w']}-{r['l']}"
        for conf in ("east", "west")
        for r in standings.get(conf, [])
    }

    col_w = 472
    for ci, (conf_key, title) in enumerate((("east", "Conferencia Este"), ("west", "Conferencia Oeste"))):
        tx0 = MARGIN + ci * (col_w + 24)
        ty0 = 178
        draw.text((tx0, ty0), title, font=_get_font("serif_bold", 28), fill=_hex("ink"))
        tab_y = ty0 + 40
        head_h = 34
        row_h = 44
        tab_h = head_h + 10 * row_h
        draw.rectangle((tx0, tab_y, tx0 + col_w, tab_y + tab_h), fill=_hex("card"), outline=_hex("rule"), width=2)
        draw.rectangle((tx0, tab_y, tx0 + col_w, tab_y + head_h), fill=_hex("surface"), outline=_hex("rule"), width=1)

        fh = _get_font("sans_bold", 15)
        draw.text((tx0 + 10, tab_y + 9), "#", font=fh, fill=_hex("muted"))
        draw.text((tx0 + 82, tab_y + 9), "EQUIPO", font=fh, fill=_hex("muted"))
        draw.text((tx0 + 215, tab_y + 9), "BAL.", font=fh, fill=_hex("muted"))
        draw.text((tx0 + 305, tab_y + 9), "JD", font=fh, fill=_hex("muted"))
        draw.text((tx0 + 372, tab_y + 9), "Ú10", font=fh, fill=_hex("muted"))
        draw.text((tx0 + 428, tab_y + 9), "RC", font=fh, fill=_hex("muted"))

        rows = (standings.get(conf_key) or [])[:10]
        fr = _get_font("mono", 18)
        frb = _get_font("mono_bold", 18)
        for ri, r in enumerate(rows):
            ry = tab_y + head_h + ri * row_h
            if r["rank"] == 7:
                _draw_dashed_line(draw, tx0 + 2, ry, tx0 + col_w - 2, ry, _hex("accent"), width=3)
            elif ri > 0:
                draw.line((tx0 + 2, ry, tx0 + col_w - 2, ry), fill=_hex("rule"), width=1)

            draw.text((tx0 + 10, ry + 12), f"{r['rank']:>2}", font=fr, fill=_hex("muted"))
            delta = int(r.get("rank_delta") or 0)
            if delta > 0:
                _draw_triangle(draw, tx0 + 50, ry + 22, 11, True, _hex("positive"))
                draw.text((tx0 + 58, ry + 12), str(delta), font=_get_font("mono_bold", 15), fill=_hex("positive"))
            elif delta < 0:
                _draw_triangle(draw, tx0 + 50, ry + 22, 11, False, _hex("accent"))
                draw.text((tx0 + 58, ry + 12), str(abs(delta)), font=_get_font("mono_bold", 15), fill=_hex("accent"))
            else:
                draw.line((tx0 + 45, ry + 22, tx0 + 57, ry + 22), fill=_hex("muted"), width=2)

            draw.text((tx0 + 82, ry + 12), r["tricode"], font=frb, fill=_hex("ink"))
            if 7 <= r["rank"] <= 10:
                draw.rectangle((tx0 + 132, ry + 13, tx0 + 158, ry + 32), outline=_hex("accent"), width=1)
                _draw_centered(draw, tx0 + 145, ry + 15, "PI", _get_font("sans_bold", 12), _hex("accent"))

            draw.text((tx0 + 210, ry + 12), f"{r['w']}-{r['l']}", font=fr, fill=_hex("ink"))
            gb_txt = str(r.get("gb", "—"))
            draw.text((tx0 + 305, ry + 12), gb_txt, font=fr, fill=_hex("muted"))
            draw.text((tx0 + 365, ry + 12), str(r.get("l10", "")), font=fr, fill=_hex("muted"))
            draw.text((tx0 + 425, ry + 12), str(r.get("streak", "")), font=fr, fill=_hex("muted"))

    # Agenda próxima madrugada cuadrada
    _tz_lbl = "CEST" if any("CEST" in str(u.get("tipoff_cet", "")) for u in upcoming if isinstance(u, dict)) else ("CET" if upcoming else "")
    if not _tz_lbl:
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _ZI
        _tz_lbl = _dt.now(_ZI("Europe/Madrid")).strftime("%Z") or "CET"
    draw.text((MARGIN, 738), f"AGENDA PRÓXIMA MADRUGADA · HORA ESPAÑA ({_tz_lbl})", font=_get_font("sans_bold", 22), fill=_hex("accent"))
    ag_y = 778
    if not upcoming:
        draw.rectangle((MARGIN, ag_y, W - MARGIN, ag_y + 120), fill=_hex("card"), outline=_hex("rule"), width=2)
        _draw_centered(draw, W // 2, ag_y + 44, "Sin partidos programados para la próxima madrugada.", _get_font("sans", 24), _hex("muted"))
        return img

    cols = 3 if len(upcoming) >= 5 else 2
    max_cells = 12 if cols == 3 else 4
    shown = upcoming[:max_cells]
    extra_n = len(upcoming) - len(shown)
    rows_n = (len(shown) + (1 if extra_n > 0 else 0) + cols - 1) // cols
    gap_x, gap_y = 16, 14
    cw = (INNER_W - gap_x * (cols - 1)) // cols
    ch = min(130, (446 - gap_y * (rows_n - 1)) // max(1, rows_n))

    items = list(shown)
    if extra_n > 0:
        items.append({"extra": extra_n})

    for i, u in enumerate(items):
        r, c = divmod(i, cols)
        bx0 = MARGIN + c * (cw + gap_x)
        by0 = ag_y + r * (ch + gap_y)
        draw.rectangle((bx0, by0, bx0 + cw, by0 + ch), fill=_hex("card"), outline=_hex("rule"), width=2)
        if "extra" in u:
            _draw_centered(draw, bx0 + cw // 2, by0 + ch // 2 - 14, f"+{u['extra']} partidos", _get_font("sans_bold", 22), _hex("accent"))
            continue
        t_txt = f"{u['date_es']} · {u['tipoff_cet']}"
        f_t = _get_font("mono_bold", 16)
        tw = draw.textlength(t_txt, font=f_t) + 18
        tx0 = bx0 + (cw - tw) // 2
        ty0 = by0 + 14
        draw.rectangle((tx0, ty0, tx0 + tw, ty0 + 26), fill=_hex("surface"), outline=_hex("rule"), width=1)
        _draw_centered(draw, bx0 + cw // 2, ty0 + 4, t_txt, f_t, _hex("accent"))

        mt_y = by0 + 48 if ch >= 100 else by0 + 45
        ar = records_map.get(u["away"], "")
        hr = records_map.get(u["home"], "")
        _draw_centered(draw, bx0 + cw // 2 - 58, mt_y, u["away"], _get_font("sans_bold", 23), _hex("ink"))
        _draw_centered(draw, bx0 + cw // 2, mt_y + 4, "@", _get_font("sans_bold", 18), _hex("muted"))
        _draw_centered(draw, bx0 + cw // 2 + 58, mt_y, u["home"], _get_font("sans_bold", 23), _hex("ink"))
        if ch >= 100 and (ar or hr):
            _draw_centered(draw, bx0 + cw // 2 - 58, mt_y + 28, f"({ar})", _get_font("mono", 15), _hex("muted"))
            _draw_centered(draw, bx0 + cw // 2 + 58, mt_y + 28, f"({hr})", _get_font("mono", 15), _hex("muted"))

    return img



def _fmt_es_dec(val: float | int | None, decimals: int = 1) -> str:
    if val is None:
        return "—"
    return f"{float(val):.{decimals}f}".replace(".", ",")


def _spanish_status_style(status_code: str, won: bool | None = None) -> tuple[str, str, str]:
    if status_code == "played":
        bar = _hex("positive") if won else _hex("ink")
        return bar, bar, _hex("paper")
    if status_code == "injury":
        return _hex("accent"), "#F1DFDC", _hex("accent")
    if status_code == "dnp":
        return "#8A6D3B", "#EFE5D2", "#6E5429"
    if status_code == "gleague":
        return "#2F4E6F", "#DFE7EF", "#253F5B"
    if status_code == "inactive":
        return _hex("muted"), _hex("surface"), _hex("ink")
    return _hex("rule"), _hex("surface"), _hex("muted")


def _draw_pill_box(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font,
    bg: str,
    fg: str,
    pad_x: int = 16,
    h: int = 34,
    radius: int = 6,
    align_right: bool = False,
) -> int:
    tw = int(draw.textlength(text, font=font))
    pw = tw + pad_x * 2
    x0 = x - pw if align_right else x
    draw.rounded_rectangle((x0, y, x0 + pw, y + h), radius=radius, fill=bg)
    bbox = draw.textbbox((0, 0), text, font=font)
    th = bbox[3] - bbox[1]
    ty = y + (h - th) // 2 - bbox[1]
    draw.text((x0 + pad_x, ty), text, font=font, fill=fg)
    return pw


def _render_spanish(edition: dict, credits: dict, idx: int, total: int) -> Image.Image:
    img, draw = _base_slide(edition, idx, total)
    sp = edition.get("spanish") or {}
    mode = str(sp.get("mode") or "none")
    badge = str(sp.get("badge") or "ESPAÑOLES EN LA NBA")
    players = [p for p in (sp.get("players") or []) if isinstance(p, dict)]
    hero = sp.get("hero") if isinstance(sp.get("hero"), dict) else None
    counts = sp.get("counts") or {}
    played_n = int(counts.get("played") or 0)
    total_n = int(counts.get("total") or len(players))

    f_kicker = _get_font("mono_bold", 20)
    f_title = _get_font("serif_bold", 44)
    f_badge = _get_font("mono_bold", 17)
    f_gmsc = _get_font("mono_bold", 18)

    kicker_txt = f"ESPAÑOLES EN LA NBA  ·  {played_n}/{total_n} EN PISTA"
    draw.text((MARGIN, 118), kicker_txt, font=f_kicker, fill=_hex("accent"))
    draw.text((MARGIN, 146), "Los españoles de la noche", font=f_title, fill=_hex("ink"))
    draw.line((MARGIN, 204, W - MARGIN, 204), fill=_hex("ink"), width=2)

    if hero and mode in ("mvp", "single"):
        hy0, hy1 = 224, 562
        top_stripe = _hex("accent") if mode == "mvp" else _hex("ink")
        draw.rectangle((MARGIN, hy0, W - MARGIN, hy1), fill=_hex("card"), outline=_hex("rule"), width=2)
        draw.rectangle((MARGIN, hy0, W - MARGIN, hy0 + 6), fill=top_stripe)

        pbox = (MARGIN + 24, hy0 + 24, MARGIN + 24 + 216, hy1 - 24)
        _paste_portrait_frame(
            img,
            pbox,
            int(hero.get("person_id") or 0),
            str(hero.get("team") or ""),
            str(hero.get("jersey") or ""),
            credits,
            name=str(hero.get("name") or ""),
        )
        draw = ImageDraw.Draw(img)

        rx0 = pbox[2] + 28
        rx1 = W - MARGIN - 24
        rw = rx1 - rx0

        _draw_pill_box(draw, rx0, hy0 + 26, badge, f_badge, top_stripe, _hex("paper"), pad_x=14, h=34)
        gm_txt = f"GmSc {_fmt_es_dec(hero.get('game_score'))}"
        _draw_pill_box(draw, rx1, hy0 + 26, gm_txt, f_gmsc, _hex("surface"), _hex("ink"), pad_x=12, h=34, align_right=True)

        f_hero_name = _get_font("serif_bold", 42)
        h_name = _fit_text(draw, str(hero.get("name") or ""), f_hero_name, rw)
        draw.text((rx0, hy0 + 74), h_name, font=f_hero_name, fill=_hex("ink"))

        team = str(hero.get("team") or "")
        jersey = str(hero.get("jersey") or "")
        pos = str(hero.get("pos") or "")
        opp = str(hero.get("opp") or "")
        vs_sep = "vs" if hero.get("is_home") else "@"
        score_line = str(hero.get("score_line") or "")
        won = bool(hero.get("won"))
        res_word = "VICTORIA" if won else "DERROTA"
        res_color = _hex("positive") if won else _hex("accent")

        f_meta = _get_font("sans_bold", 21)
        left_meta = f"{team}" + (f" #{jersey}" if jersey else "") + (f" · {pos}" if pos else "") + f"   |   {vs_sep} {opp} ({score_line}) · "
        if draw.textlength(left_meta + res_word, font=f_meta) <= rw:
            draw.text((rx0, hy0 + 130), left_meta, font=f_meta, fill=_hex("muted"))
            lw = draw.textlength(left_meta, font=f_meta)
            draw.text((rx0 + lw, hy0 + 130), res_word, font=f_meta, fill=res_color)
        else:
            f_meta_sm = _get_font("sans_bold", 19)
            draw.text((rx0, hy0 + 131), _fit_text(draw, left_meta + res_word, f_meta_sm, rw), font=f_meta_sm, fill=_hex("muted"))

        tiles = [
            (str(hero.get("pts", 0)), "PTS"),
            (str(hero.get("reb", 0)), "REB"),
            (str(hero.get("ast", 0)), "AST"),
            (str(hero.get("minutes") or "0:00"), "MIN"),
            (str(hero.get("fg") or "0/0"), "TC"),
        ]
        gap = 10
        tile_w = (rw - gap * 4) // 5
        ty0, ty1 = hy0 + 174, hy0 + 266
        f_tval = _get_font("serif_bold", 34)
        f_tval_sm = _get_font("serif_bold", 28)
        f_tlbl = _get_font("mono_bold", 16)
        for ti, (val_s, lbl_s) in enumerate(tiles):
            tx0 = rx0 + ti * (tile_w + gap)
            tx1 = tx0 + tile_w
            draw.rectangle((tx0, ty0, tx1, ty1), fill=_hex("surface"), outline=_hex("rule"), width=1)
            fv = f_tval if len(val_s) <= 3 else f_tval_sm
            _draw_centered(draw, (tx0 + tx1) // 2, ty0 + 14 if fv == f_tval else ty0 + 18, val_s, fv, _hex("ink"))
            _draw_centered(draw, (tx0 + tx1) // 2, ty1 - 27, lbl_s, f_tlbl, _hex("muted"))

        pm = int(hero.get("plus_minus") or 0)
        pm_s = f"+{pm}" if pm > 0 else str(pm)
        sec_line = (
            f"3P {hero.get('tp', '0/0')} · TL {hero.get('ft', '0/0')} · "
            f"ROB {hero.get('stl', 0)} · TAP {hero.get('blk', 0)} · "
            f"PÉR {hero.get('tov', 0)} · +/- {pm_s}"
        )
        f_sec = _get_font("mono", 18)
        draw.text((rx0, hy0 + 286), _fit_text(draw, sec_line, f_sec, rw), font=f_sec, fill=_hex("muted"))

        rest = [p for p in players if not (p.get("person_id") == hero.get("person_id") and p.get("name") == hero.get("name"))]
        list_kicker = "RESTO DE ESPAÑOLES"
        list_kicker_y = hy1 + 28
        list_y0 = list_kicker_y + 36
    else:
        ny0, ny1 = 224, 434
        draw.rectangle((MARGIN, ny0, W - MARGIN, ny1), fill=_hex("card"), outline=_hex("rule"), width=2)
        draw.rectangle((MARGIN, ny0, W - MARGIN, ny0 + 6), fill=_hex("muted"))
        pw = int(draw.textlength(badge, font=f_badge)) + 28
        _draw_pill_box(draw, (W - pw) // 2, ny0 + 36, badge, f_badge, _hex("surface"), _hex("muted"), pad_x=14, h=34)
        f_none_h = _get_font("serif_bold", 38)
        _draw_centered(draw, W // 2, ny0 + 92, "Noche sin españoles en pista", f_none_h, _hex("ink"))
        summary_line = str(sp.get("summary_line") or f"0/{total_n} con minutos en esta jornada")
        f_none_s = _get_font("sans", 22)
        _draw_centered(draw, W // 2, ny0 + 152, _fit_text(draw, summary_line, f_none_s, INNER_W - 80), f_none_s, _hex("muted"))

        rest = players
        list_kicker = f"ESTADO DE LOS {len(rest)} ESPAÑOLES"
        list_kicker_y = ny1 + 30
        list_y0 = list_kicker_y + 36

    draw.text((MARGIN, list_kicker_y), list_kicker, font=_get_font("mono_bold", 18), fill=_hex("muted"))

    n = len(rest)
    if n > 0:
        rgap = 16
        avail = 1202 - list_y0
        row_h = min(126 if hero else 124, max(76, (avail - rgap * (n - 1)) // n))
        av_size = min(78, max(54, row_h - 30))
        f_rname = _get_font("serif_bold", 28 if row_h >= 100 else 24)
        f_rteam = _get_font("mono", 18 if row_h >= 100 else 16)
        f_rsub = _get_font("sans", 19 if row_h >= 100 else 17)
        f_rstat = _get_font("sans_bold", 24 if row_h >= 100 else 21)
        f_rgm = _get_font("mono_bold", 17 if row_h >= 100 else 15)
        f_rpill = _get_font("mono_bold", 17 if row_h >= 100 else 15)

        for ri, p in enumerate(rest):
            ry0 = list_y0 + ri * (row_h + rgap)
            ry1 = ry0 + row_h
            cy = (ry0 + ry1) // 2
            scode = str(p.get("status_code") or "no_game")
            bar_c, pill_bg, pill_fg = _spanish_status_style(scode, p.get("won"))

            draw.rectangle((MARGIN, ry0, W - MARGIN, ry1), fill=_hex("card"), outline=_hex("rule"), width=2)
            draw.rectangle((MARGIN, ry0, MARGIN + 6, ry1), fill=bar_c)

            av = _make_avatar(
                int(p.get("person_id") or 0),
                str(p.get("jersey") or ""),
                av_size,
                bar_c,
                3,
                credits,
                team=str(p.get("team") or ""),
                name=str(p.get("name") or ""),
            )
            img.paste(av, (MARGIN + 22, cy - av_size // 2), av)
            draw = ImageDraw.Draw(img)

            tx = MARGIN + 22 + av_size + 20
            right_edge = W - MARGIN - 24

            if p.get("played"):
                stat_txt = f"{p.get('pts', 0)} PTS · {p.get('reb', 0)} REB · {p.get('ast', 0)} AST"
                gm_txt = f"GmSc {_fmt_es_dec(p.get('game_score'))} · {p.get('minutes', '0:00')} min"
                sw = int(max(draw.textlength(stat_txt, font=f_rstat), draw.textlength(gm_txt, font=f_rgm)))
                draw.text((right_edge - draw.textlength(stat_txt, font=f_rstat), cy - 28), stat_txt, font=f_rstat, fill=_hex("ink"))
                draw.text((right_edge - draw.textlength(gm_txt, font=f_rgm), cy + 6), gm_txt, font=f_rgm, fill=_hex("muted"))
                text_max_w = max(180, (right_edge - sw - 22) - tx)

                vs_sep = "vs" if p.get("is_home") else "@"
                res_char = "G" if p.get("won") else "P"
                pm = int(p.get("plus_minus") or 0)
                pm_s = f"+{pm}" if pm > 0 else str(pm)
                sub_txt = f"{res_char} {vs_sep} {p.get('opp', '')} ({p.get('score_line', '')}) · TC {p.get('fg', '0/0')} · 3P {p.get('tp', '0/0')} · +/- {pm_s}"
            else:
                plabel = str(p.get("status_label") or "SIN PARTIDO")
                pw = _draw_pill_box(draw, right_edge, cy - 17, plabel, f_rpill, pill_bg, pill_fg, pad_x=14, h=34, align_right=True)
                text_max_w = max(180, (right_edge - pw - 20) - tx)
                sub_txt = str(p.get("status_detail") or "")
                if p.get("opp") and p.get("score_line"):
                    vs_sep = "vs" if p.get("is_home") else "@"
                    sub_txt = f"{vs_sep} {p.get('opp')} ({p.get('score_line')}) · {sub_txt}" if sub_txt else f"{vs_sep} {p.get('opp')} ({p.get('score_line')})"

            pname = _fit_text(draw, str(p.get("name") or ""), f_rname, text_max_w)
            draw.text((tx, cy - 30), pname, font=f_rname, fill=_hex("ink"))
            nw = draw.textlength(pname, font=f_rname)
            t_tag = f"  ·  {p.get('team', '')}" + (f" #{p.get('jersey')}" if p.get("jersey") else "")
            if nw + draw.textlength(t_tag, font=f_rteam) <= text_max_w:
                draw.text((tx + nw, cy - 22), t_tag, font=f_rteam, fill=_hex("muted"))

            draw.text((tx, cy + 8), _fit_text(draw, sub_txt, f_rsub, text_max_w), font=f_rsub, fill=_hex("muted"))

    note = str(sp.get("criteria_note") or "Criterio: Game Score (Hollinger) sobre box score oficial; desempate por victoria, puntos y minutos.")
    f_note = _get_font("sans", 17)
    draw.text((MARGIN, 1222), _fit_text(draw, note, f_note, INNER_W), font=f_note, fill=_hex("muted"))
    return img


def render_carousel(edition: dict, out_dir: Path) -> list[Path]:
    social_dir = out_dir / "social"
    social_dir.mkdir(parents=True, exist_ok=True)
    # Limpiar PNG previos de la misma edición por si cambió el número de slides
    for old in social_dir.glob("slide_*.png"):
        old.unlink()

    credits = _load_credits()
    games = edition.get("games") or []
    max_per_slide = 5
    game_chunks = [games[i:i + max_per_slide] for i in range(0, len(games), max_per_slide)] or [[]]

    has_spanish = bool((edition.get("spanish") or {}).get("players"))
    esp_idx = 4 + len(game_chunks) + 1
    total = esp_idx + (1 if has_spanish else 0)  # españoles penúltima + tabla/agenda al cierre
    saved: list[tuple[str, str, Path]] = []

    slide_specs: list[tuple[str, str, callable]] = [
        ("slide_01_portada.png", "Portada", lambda i: _render_cover(edition, credits, i, total)),
        ("slide_02_mvp.png", "MVP ganador", lambda i: _render_mvp(edition, credits, i, total)),
        ("slide_03_quinteto.png", "Quinteto ideal en pista", lambda i: _render_court(edition, credits, i, total)),
        ("slide_04_lideres.png", "Señales frías (6 líderes)", lambda i: _render_signals(edition, credits, i, total)),
    ]
    for ci, ch in enumerate(game_chunks, 1):
        suffix = f"_{ci}" if len(game_chunks) > 1 else ""
        lbl = f"Marcadores y duelos 2 vs 2 ({ci}/{len(game_chunks)})" if len(game_chunks) > 1 else "Marcadores y duelos 2 vs 2"
        slide_specs.append((
            f"slide_{4 + ci:02d}_marcadores{suffix}.png",
            lbl,
            lambda i, chunk=ch, cidx=ci: _render_games_chunk(edition, chunk, cidx, len(game_chunks), credits, i, total),
        ))
    _up_list = edition.get("upcoming_cet") or []
    _ag_tz = "CEST" if any("CEST" in str(u.get("tipoff_cet", "")) for u in _up_list if isinstance(u, dict)) else ("CET" if _up_list else "")
    if not _ag_tz:
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _ZI
        _ag_tz = _dt.now(_ZI("Europe/Madrid")).strftime("%Z") or "CET"
    if has_spanish:
        _sp_head = str((edition.get("spanish") or {}).get("headline") or "Españoles en la NBA")
        slide_specs.append((
            f"slide_{esp_idx:02d}_espanoles.png",
            _sp_head,
            lambda i: _render_spanish(edition, credits, i, total),
        ))
    slide_specs.append((
        f"slide_{total:02d}_tabla_agenda.png",
        f"Clasificación Top 10 y Agenda {_ag_tz}",
        lambda i: _render_standings_and_agenda(edition, i, total),
    ))

    out_paths: list[Path] = []
    for idx, (fname, label, builder) in enumerate(slide_specs, 1):
        im = builder(idx)
        p = social_dir / fname
        im.save(p, format="PNG", optimize=True)
        out_paths.append(p)
        saved.append((fname, label, p))

    # Galería local para previsualizar el carrusel 4:5 entero
    cards_html = "\n".join(
        f'<figure class="slide">'
        f'<img src="./{html.escape(fname)}" alt="{html.escape(label)}" loading="lazy" />'
        f'<figcaption><strong>{i:02d}/{total:02d}</strong> · {html.escape(label)} '
        f'<a href="./{html.escape(fname)}" download>Descargar PNG</a></figcaption>'
        f'</figure>'
        for i, (fname, label, _) in enumerate(saved, 1)
    )
    gallery = f'''<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(BRAND_NAME)} · Carrusel 4:5 · {html.escape(edition.get("slate_date", ""))}</title>
  <style>
    body {{
      margin: 0; padding: 28px 18px 60px;
      background: {PALETTE["paper"]}; color: {PALETTE["ink"]};
      font-family: system-ui, -apple-system, sans-serif;
    }}
    header {{
      max-width: 1180px; margin: 0 auto 24px;
      border-top: 3px solid {PALETTE["ink"]};
      border-bottom: 1px solid {PALETTE["rule"]};
      padding: 12px 0;
      display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 10px;
    }}
    h1 {{ margin: 0; font-family: Georgia, serif; font-size: 1.7rem; }}
    .meta {{ font-size: 0.85rem; color: {PALETTE["muted"]}; }}
    .grid {{
      max-width: 1180px; margin: 0 auto;
      display: grid; grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
      gap: 20px;
    }}
    .slide {{
      margin: 0; background: {PALETTE["card"]};
      border: 1px solid {PALETTE["rule"]}; padding: 10px;
    }}
    .slide img {{
      width: 100%; height: auto; display: block;
      border: 1px solid {PALETTE["rule"]};
    }}
    figcaption {{
      margin-top: 8px; font-size: 0.8rem; color: {PALETTE["muted"]};
      display: flex; justify-content: space-between; gap: 8px; align-items: center;
    }}
    figcaption a {{
      color: {PALETTE["accent"]}; font-weight: 700; text-decoration: none;
    }}
  </style>
</head>
<body>
  <header>
    <h1>{html.escape(BRAND_NAME)} · Carrusel 4:5 (1080×1350)</h1>
    <div class="meta">Jornada {html.escape(edition.get("slate_date", ""))} · {len(saved)} láminas listas para IG/TikTok · <a href="../index.html" style="color:{PALETTE["accent"]};">Volver al briefing web</a></div>
  </header>
  <main class="grid">
    {cards_html}
  </main>
</body>
</html>'''
    (social_dir / "index.html").write_text(gallery, encoding="utf-8")
    return out_paths
