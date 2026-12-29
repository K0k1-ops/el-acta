from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

from core.config import BRAND_NAME, BRAND_TAGLINE, PALETTE
from core.renderer.carousel_png import _get_font

MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _fecha_es(iso_date: str) -> str:
    try:
        y, m, d = iso_date.split("-")
        return f"{int(d)} de {MESES_ES[int(m)]} de {y}"
    except Exception:
        return iso_date


def _pct_es(val) -> str:
    try:
        return f"{float(val):.1f}%".replace(".", ",")
    except Exception:
        return "0,0%"


def _pm_es(val) -> str:
    try:
        n = int(val)
    except Exception:
        return "0"
    if n > 0:
        return f"+{n}"
    if n < 0:
        return f"−{abs(n)}"
    return "0"


def _centered(draw: ImageDraw.ImageDraw, cx: int, y: int, text: str, font, fill: str) -> None:
    w = draw.textlength(text, font=font)
    draw.text((cx - w / 2, y), text, font=font, fill=fill)


def _fit(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    if draw.textlength(text, font=font) <= max_w:
        return text
    ell = "…"
    out = text
    while out and draw.textlength(out + ell, font=font) > max_w:
        out = out[:-1].rstrip()
    return (out + ell) if out else ell


def render_tg_card(edition: dict, out_path: Path) -> Path:
    W, H = 1200, 700
    M = 84
    img = Image.new("RGB", (W, H), PALETTE["paper"])
    draw = ImageDraw.Draw(img)

    slate_date = str(edition.get("slate_date") or "")
    games = edition.get("games") or []
    mvp = edition.get("mvp")

    # Cabecera idéntica a la portada web
    draw.rectangle((M, 34, W - M, 38), fill=PALETTE["ink"])
    _centered(draw, W // 2, 54, "ARCHIVO Y EDICIÓN DIARIA · NBA", _get_font("sans_bold", 18), PALETTE["muted"])
    _centered(draw, W // 2, 78, BRAND_NAME, _get_font("serif_bold", 64), PALETTE["ink"])
    _centered(draw, W // 2, 150, BRAND_TAGLINE, _get_font("serif_italic", 22), PALETTE["muted"])
    draw.line((M, 190, W - M, 190), fill=PALETTE["ink"], width=2)

    # Tarjeta principal
    cx0, cy0, cx1, cy1 = M, 218, W - M, 612
    draw.rectangle((cx0, cy0, cx1, cy1), fill=PALETTE["card"], outline=PALETTE["rule"], width=2)
    draw.rectangle((cx0, cy0, cx1, cy0 + 6), fill=PALETTE["accent"])

    pad_x = cx0 + 42
    inner_w = (cx1 - cx0) - 84
    draw.text((pad_x, cy0 + 30), "ÚLTIMA EDICIÓN PUBLICADA", font=_get_font("sans_bold", 17), fill=PALETTE["accent"])
    title = f"Jornada del {_fecha_es(slate_date)}"
    draw.text((pad_x, cy0 + 58), _fit(draw, title, _get_font("serif_bold", 42), inner_w), font=_get_font("serif_bold", 42), fill=PALETTE["ink"])
    _up = edition.get("upcoming_cet") or []
    _tz_lbl = "CEST" if any("CEST" in str(u.get("tipoff_cet", "")) for u in _up if isinstance(u, dict)) else ("CET" if _up else "")
    if not _tz_lbl:
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _ZI
        _tz_lbl = _dt.now(_ZI("Europe/Madrid")).strftime("%Z") or "CET"
    sub = f"{len(games)} partidos analizados · Quinteto en media pista, 6 líderes, duelos 2 vs 2, tabla y agenda {_tz_lbl}."
    draw.text((pad_x, cy0 + 114), _fit(draw, sub, _get_font("sans", 20), inner_w), font=_get_font("sans", 20), fill=PALETTE["muted"])

    # Bloque MVP ganador
    bx0, by0, bx1, by1 = pad_x, cy0 + 160, cx1 - 42, cy0 + 306
    draw.rectangle((bx0, by0, bx1, by1), fill=PALETTE["surface"], outline=PALETTE["rule"], width=2)
    mx = bx0 + 28
    mw = (bx1 - bx0) - 56
    if mvp:
        draw.text((mx, by0 + 22), "MVP GANADOR", font=_get_font("sans_bold", 16), fill=PALETTE["accent"])
        mvp_name = f"{mvp['name']} ({mvp['team']})"
        draw.text((mx, by0 + 50), _fit(draw, mvp_name, _get_font("sans_bold", 30), mw), font=_get_font("sans_bold", 30), fill=PALETTE["ink"])
        stats = (
            f"{mvp['pts']} PTS · {mvp['reb']} REB · {mvp['ast']} AST · "
            f"{_pct_es(mvp.get('fg_pct', 0))} TC · 3P {mvp.get('tp', '0/0')} · {_pm_es(mvp.get('plus_minus', 0))}"
        )
        draw.text((mx, by0 + 96), _fit(draw, stats, _get_font("mono", 23), mw), font=_get_font("mono", 23), fill=PALETTE["ink"])
    else:
        draw.text((mx, by0 + 60), "Resumen disponible en el briefing completo.", font=_get_font("sans", 22), fill=PALETTE["muted"])

    # Indicación limpia para los botones reales de Telegram justo debajo de la foto
    draw.text(
        (pad_x, cy0 + 340),
        "Pulsa los botones de abajo para elegir vista: briefing completo, carrusel 4:5 o archivo.",
        font=_get_font("sans", 19),
        fill=PALETTE["muted"],
    )

    # Pie exterior
    draw.line((M, 634, W - M, 634), fill=PALETTE["rule"], width=1)
    draw.text(
        (M, 646),
        f"Edición {slate_date} · Datos verificados de box score oficial.",
        font=_get_font("sans", 17),
        fill=PALETTE["muted"],
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG", optimize=True)
    return out_path
