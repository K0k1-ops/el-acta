from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from core.config import CONTENT_DIR, PALETTE, ROOT
from core.renderer.carousel_4x5 import _resolve_font_path
from sports.nba.player_library import resolve_player_photo

SW, SH, SM = 1080, 1920, 68
PAPER = PALETTE.get("paper", "#F6F2E9")
CARD_BG = PALETTE.get("card", "#FBF8F2")
INK = PALETTE.get("ink", "#181615")
MUTED = PALETTE.get("muted", "#6B655D")
ACCENT = PALETTE.get("accent", "#B33A22")
LINE = PALETTE.get("line", "#D8D0C2")
SOFT_BG = "#EFE9DD"
GREEN = "#2F5D4B"
AMBER = "#9A6316"
RESAMPLE = getattr(Image, "Resampling", Image).LANCZOS


def _font(size: int, bold: bool = False, serif: bool = False) -> ImageFont.FreeTypeFont:
    fp = _resolve_font_path(bold=bold, serif=serif)
    return ImageFont.truetype(fp, size) if fp else ImageFont.load_default()


def _fit(d: ImageDraw.ImageDraw, text: str, font: Any, max_w: int) -> str:
    t = " ".join(str(text or "").split())
    if d.textlength(t, font=font) <= max_w:
        return t
    while len(t) > 1 and d.textlength(t + "…", font=font) > max_w:
        t = t[:-1].rstrip()
    return t + "…"


def _wrap(d: ImageDraw.ImageDraw, text: str, font: Any, max_w: int, max_lines: int = 2) -> list[str]:
    words = " ".join(str(text or "").split()).split()
    if not words:
        return []
    lines, cur = [], words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        if d.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _fit(d, lines[-1] + " …", font, max_w)
    return lines


def _pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str, bg: str, fg: str, font: Any, px: int = 18, h: int = 44) -> int:
    tw = int(d.textlength(text, font=font))
    w = tw + px * 2
    d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg)
    fs = getattr(font, "size", 22)
    d.text((x + px, y + (h - fs) // 2 - 2), text, font=font, fill=fg)
    return w


def _base(eyebrow: str, right_lbl: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (SW, SH), PAPER)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, SW, 14], fill=ACCENT)
    # Zona segura superior: avatar e indicadores IG ocupan aprox 0..220
    fe = _font(24, bold=True)
    d.text((SM, 232), eyebrow, font=fe, fill=ACCENT)
    fr = _font(23)
    rt = _fit(d, right_lbl, fr, 320)
    d.text((SW - SM - d.textlength(rt, font=fr), 233), rt, font=fr, fill=MUTED)
    d.line([(SM, 282), (SW - SM, 282)], fill=LINE, width=2)
    # Línea discreta de cierre sobre zona segura inferior (1580..1920 para stickers)
    d.line([(SM, 1556), (SW - SM, 1556)], fill=LINE, width=2)
    d.text((SM, 1574), "EL ACTA  ·  NBA", font=_font(20, bold=True), fill=MUTED)
    return img, d


def _open_rgba(path: Path) -> Image.Image | None:
    if not path.is_file():
        return None
    try:
        with Image.open(path) as im:
            return im.convert("RGBA")
    except Exception:
        return None


def _load_fixed_cutout(
    name: str,
    team: str = "",
    espn_id: Any = "",
    nba_id: Any = "",
    headshot_file: str = "",
    headshot_rel: str = "",
    offline: bool = False,
) -> Image.Image | None:
    # 1) Biblioteca fija (locked/{EQUIPO}/) — descarga y fija si offline=False
    last_status = ""
    try:
        hit = resolve_player_photo(
            name=name,
            team=team,
            espn_id=espn_id,
            nba_person_id=nba_id,
            allow_network=not offline,
        )
        last_status = str(hit.get("status") or "")
        lp = hit.get("path")
        if lp:
            img = _open_rgba(Path(lp))
            if img is not None:
                return img
    except Exception as exc:
        last_status = f"error:{exc}"

    # 2) Ruta explícita guardada en parte.json / oficial.json
    for raw in (headshot_rel, headshot_file):
        val = str(raw or "").strip()
        if not val:
            continue
        cand = Path(val)
        if not cand.is_absolute():
            cand = ROOT / cand
        img = _open_rgba(cand)
        if img is not None:
            return img

    # 3) Cachés locales de recortes oficiales (ESPN / NBA CDN)
    eid = str(espn_id or "").strip()
    if eid.isdigit():
        img = _open_rgba(ROOT / "sports" / "nba" / "media" / "oficial_headshots" / f"{eid}.png")
        if img is not None:
            return img
    nid = str(nba_id or "").strip()
    if nid.isdigit():
        img = _open_rgba(ROOT / "sports" / "nba" / "media" / "headshots" / f"{nid}.png")
        if img is not None:
            return img

    print(
        f"[FOTO AVISO] Sin recorte para {name!r} (team={team!r}, espn_id={eid!r}, nba_id={nid!r}, "
        f"offline={offline}, status={last_status!r})"
    )
    return None


def _paste_bottom_center(img: Image.Image, rgba: Image.Image, box: tuple[int, int, int, int]) -> None:
    x0, y0, x1, y1 = box
    copy = rgba.copy()
    # Recorta aire transparente para que el jugador llene mejor la tarjeta
    if copy.mode == "RGBA":
        bbox = copy.getchannel("A").getbbox()
        if bbox and (bbox[2] - bbox[0]) >= 50 and (bbox[3] - bbox[1]) >= 50:
            copy = copy.crop(bbox)
    copy.thumbnail((x1 - x0, y1 - y0), RESAMPLE)
    px = x0 + ((x1 - x0) - copy.width) // 2
    py = y1 - copy.height
    img.paste(copy, (px, py), copy)


def _save_jpg(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, format="JPEG", quality=92, optimize=True, progressive=True)



def _mvp_sources(obj: dict[str, Any]) -> list[dict[str, Any]]:
    srcs = [obj]
    for sub in ("stats", "box", "boxscore", "totals", "line"):
        v = obj.get(sub)
        if isinstance(v, dict):
            srcs.append(v)
    return srcs


def _pick_val(sources: list[dict[str, Any]], *keys: str) -> Any:
    for s in sources:
        for k in keys:
            if k in s and s[k] is not None and s[k] != "":
                return s[k]
    return None


def _fmt_int(val: Any) -> str:
    if val is None:
        return ""
    try:
        return str(int(round(float(str(val).strip()))))
    except Exception:
        return str(val).strip()


def _fmt_pct(val: Any) -> str:
    if val is None:
        return ""
    try:
        f = float(str(val).strip().replace("%", "").replace(",", "."))
        if 0.0 < f <= 1.0:
            f *= 100.0
        return f"{f:.1f}%".replace(".", ",")
    except Exception:
        return ""


def _fmt_pm(val: Any) -> tuple[str, int | None]:
    if val is None:
        return "", None
    try:
        n = int(round(float(str(val).strip().replace("−", "-"))))
    except Exception:
        return "", None
    if n > 0:
        return f"+{n}", n
    if n < 0:
        return f"−{abs(n)}", n
    return "0", 0


def _pos_es(raw: Any) -> str:
    m = {
        "G": "Exterior", "F": "Alero / AP", "C": "Pívot",
        "PG": "Base", "SG": "Escolta", "SF": "Alero", "PF": "Ala-pívot",
        "G-F": "Exterior", "F-G": "Alero", "F-C": "Interior", "C-F": "Interior",
    }
    return m.get(str(raw or "").strip().upper(), str(raw or "").strip())


def _extract_mvp_stats(mvp: dict[str, Any]) -> dict[str, Any]:
    srcs = _mvp_sources(mvp)
    out: dict[str, Any] = {
        "pts": _pick_val(srcs, "pts", "points", "puntos"),
        "reb": _pick_val(srcs, "reb", "rebounds", "trb", "rebotes"),
        "ast": _pick_val(srcs, "ast", "assists", "asistencias"),
        "stl": _pick_val(srcs, "stl", "steals", "robos", "rob"),
        "blk": _pick_val(srcs, "blk", "blocks", "tapones", "tap"),
        "tov": _pick_val(srcs, "tov", "to", "turnovers", "perdidas", "per"),
        "oreb": _pick_val(srcs, "oreb", "off_reb", "reb_of"),
        "dreb": _pick_val(srcs, "dreb", "def_reb", "reb_def"),
        "pm": _pick_val(srcs, "plus_minus", "pm", "plusMinusPoints", "mas_menos"),
        "fgm": _pick_val(srcs, "fgm", "fg_made"),
        "fga": _pick_val(srcs, "fga", "fg_att"),
        "fg_pct": _pick_val(srcs, "fg_pct", "fgPct", "tc_pct"),
        "fg3m": _pick_val(srcs, "fg3m", "fg3_made", "tpm", "t3m"),
        "fg3a": _pick_val(srcs, "fg3a", "fg3_att", "tpa", "t3a"),
        "fg3_pct": _pick_val(srcs, "fg3_pct", "fg3Pct", "tp_pct", "t3_pct"),
        "ftm": _pick_val(srcs, "ftm", "ft_made"),
        "fta": _pick_val(srcs, "fta", "ft_att"),
        "ft_pct": _pick_val(srcs, "ft_pct", "ftPct", "tl_pct"),
        "ts_pct": _pick_val(srcs, "ts_pct", "tsPct"),
        "gmsc": _pick_val(srcs, "game_score", "gmsc", "gscore", "impact_score", "eff", "pir", "valoracion"),
        "min": _pick_val(srcs, "minutes", "min", "minutes_num"),
    }
    sl = str(mvp.get("score_line") or "")
    if sl:
        for k, pat in (
            ("pts", r"(\d+)\s*(?:PTS|pts|puntos?)\b"),
            ("reb", r"(\d+)\s*(?:REB|reb|rebotes?)\b"),
            ("ast", r"(\d+)\s*(?:AST|ast|asist\.?|asistencias?)\b"),
            ("stl", r"(\d+)\s*(?:ROB|STL|rob|stl)\b"),
            ("blk", r"(\d+)\s*(?:TAP|BLK|tap|blk)\b"),
        ):
            if out[k] is None:
                m = re.search(pat, sl)
                if m:
                    out[k] = m.group(1)
        if out["pm"] is None:
            m = re.search(r"(?:\+/-|±)\s*([+\-−]?\d+)|([+\-−]\d+)\s*(?:\+/-|±)", sl)
            if m:
                out["pm"] = m.group(1) or m.group(2)
        for mk, ak, pat in (
            ("fgm", "fga", r"(\d+)\s*/\s*(\d+)\s*(?:TC|FG)\b"),
            ("fg3m", "fg3a", r"(\d+)\s*/\s*(\d+)\s*(?:T3|3P|3PT)\b"),
            ("ftm", "fta", r"(\d+)\s*/\s*(\d+)\s*(?:TL|FT)\b"),
        ):
            if out[mk] is None and out[ak] is None:
                m = re.search(pat, sl, re.IGNORECASE)
                if m:
                    out[mk], out[ak] = m.group(1), m.group(2)
    return out


def _find_game_score(games: list[dict[str, Any]], team: str, opp: str) -> str:
    t, o = str(team or "").upper(), str(opp or "").upper()
    for g in games:
        a, h = str(g.get("away") or "").upper(), str(g.get("home") or "").upper()
        if t and o and {a, h} == {t, o}:
            return f"{a} {g.get('away_score', '')} – {g.get('home_score', '')} {h}"
    return ""


def _draw_centered(d: ImageDraw.ImageDraw, cx: int, y: int, text: str, font: Any, fill: str) -> None:
    d.text((cx - d.textlength(text, font=font) / 2, y), text, font=font, fill=fill)


def _build_daily_stories(target_date: str, out_dir: Path, offline: bool) -> list[dict[str, str]]:
    data = json.loads((CONTENT_DIR / "nba" / target_date / "edition.json").read_text(encoding="utf-8"))
    items: list[dict[str, str]] = []
    mvp = data.get("mvp") or {}
    games = data.get("games") or []

    # Story 1: MVP de la noche (foto fija + números + contexto)
    if mvp.get("name"):
        st = _extract_mvp_stats(mvp)
        team = str(mvp.get("team") or "NBA").upper()
        opp = str(mvp.get("opp") or "").upper()
        won = bool(mvp.get("won"))
        game_score = _find_game_score(games, team, opp)

        img, d = _base("MVP DE LA NOCHE", target_date)
        y = 304
        pw = _pill(
            d, SM, y,
            f"{team}  ·  {'VICTORIA' if won else 'DERROTA'}",
            ACCENT if won else MUTED, "#FFFFFF", _font(21, bold=True), px=18, h=42,
        )
        if game_score:
            _pill(d, SM + pw + 12, y, game_score, SOFT_BG, INK, _font(21, bold=True), px=18, h=42)

        y = 362
        name_txt = str(mvp["name"])
        name_fs = 62 if len(name_txt) <= 20 else 54
        fn = _font(name_fs, bold=True, serif=True)
        for ln in _wrap(d, name_txt, fn, SW - 2 * SM, 2):
            d.text((SM, y), ln, font=fn, fill=INK)
            y += name_fs + 6

        meta_parts = []
        if opp:
            meta_parts.append(f"vs {opp}")
        jersey = str(mvp.get("jersey") or "").strip()
        if jersey:
            meta_parts.append(f"#{jersey}")
        pos_lbl = _pos_es(mvp.get("raw_position"))
        if pos_lbl:
            meta_parts.append(pos_lbl)
        if mvp.get("starter") is True:
            meta_parts.append("Titular")
        elif mvp.get("starter") is False:
            meta_parts.append("Suplente")
        if st["min"] is not None:
            meta_parts.append(f"{str(st['min']).replace('min', '').strip()} min")
        d.text((SM, y + 2), _fit(d, "  ·  ".join(meta_parts), _font(25), SW - 2 * SM), font=_font(25), fill=MUTED)

        # Retrato fijo con marca de agua sutil del equipo
        cx0, cy0, cx1, cy1 = SM, max(480, y + 48), SW - SM, 1044
        d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=26, fill=CARD_BG, outline=LINE, width=2)
        f_wm = _font(210, bold=True, serif=True)
        _draw_centered(d, (cx0 + cx1) // 2, (cy0 + cy1) // 2 - 122, team, f_wm, "#EFE8DA")
        rgba = _load_fixed_cutout(
            name_txt, team=team, nba_id=mvp.get("person_id") or "", offline=offline,
        )
        if rgba is not None:
            _paste_bottom_center(img, rgba, (cx0 + 56, cy0 + 20, cx1 - 56, cy1))
        else:
            lbl = f"{team} #{jersey}".strip()
            ft = _font(104, bold=True, serif=True)
            _draw_centered(d, (cx0 + cx1) // 2, (cy0 + cy1) // 2 - 58, lbl, ft, ACCENT)

        # Tarjetas principales: PTS / REB / AST / (+/- o ROB o MIN)
        has_core = any(st[k] is not None for k in ("pts", "reb", "ast"))
        if has_core:
            tc_sub = ""
            if st["fgm"] is not None and st["fga"] is not None:
                tc_sub = f"{_fmt_int(st['fgm'])}/{_fmt_int(st['fga'])} TC"
            elif st["fg_pct"] is not None:
                tc_sub = f"{_fmt_pct(st['fg_pct'])} TC"

            reb_sub = ""
            if st["oreb"] is not None and st["dreb"] is not None:
                reb_sub = f"{_fmt_int(st['oreb'])} OF · {_fmt_int(st['dreb'])} DEF"

            ast_sub = f"{_fmt_int(st['tov'])} PÉR" if st["tov"] is not None else ""

            pm_txt, pm_num = _fmt_pm(st["pm"])
            if pm_txt:
                fourth_lbl, fourth_val = "+/−", pm_txt
                fourth_col = GREEN if (pm_num or 0) > 0 else (ACCENT if (pm_num or 0) < 0 else INK)
                fourth_sub = f"{str(st['min']).replace('min', '').strip()} MIN" if st["min"] is not None else ""
            elif st["stl"] is not None:
                fourth_lbl, fourth_val, fourth_col = "ROBOS", _fmt_int(st["stl"]), INK
                fourth_sub = f"{_fmt_int(st['blk'])} TAP" if st["blk"] is not None else ""
            elif st["min"] is not None:
                fourth_lbl, fourth_val, fourth_col = "MIN", str(st["min"]).split(":")[0], INK
                fourth_sub = "JUGADOS"
            else:
                fourth_lbl, fourth_val, fourth_col, fourth_sub = "TAP", _fmt_int(st["blk"]) or "—", INK, ""

            tiles = [
                ("PUNTOS", _fmt_int(st["pts"]) or "—", ACCENT, tc_sub),
                ("REBOTES", _fmt_int(st["reb"]) or "—", INK, reb_sub),
                ("ASIST.", _fmt_int(st["ast"]) or "—", INK, ast_sub),
                (fourth_lbl, fourth_val, fourth_col, fourth_sub),
            ]
            ty0, ty1, gap = 1068, 1262, 16
            tw = (SW - 2 * SM - 3 * gap) // 4
            for i, (lbl, val, col, sub) in enumerate(tiles):
                tx0 = SM + i * (tw + gap)
                tx1 = tx0 + tw
                d.rounded_rectangle([tx0, ty0, tx1, ty1], radius=20, fill=CARD_BG, outline=LINE, width=2)
                cx = (tx0 + tx1) // 2
                _draw_centered(d, cx, ty0 + 20, lbl, _font(20, bold=True), MUTED)
                vfs = 68 if len(val) <= 3 else 54
                _draw_centered(d, cx, ty0 + 54, val, _font(vfs, bold=True, serif=True), col)
                if sub:
                    _draw_centered(d, cx, ty0 + 146, _fit(d, sub, _font(19, bold=True), tw - 20), _font(19, bold=True), MUTED)

            # Franja secundaria de porcentajes y defensa
            sec: list[tuple[str, str, str]] = []
            if st["fgm"] is not None and st["fga"] is not None:
                fg_p = _fmt_pct(st["fg_pct"])
                if not fg_p and float(st["fga"] or 0) > 0:
                    fg_p = _fmt_pct(float(st["fgm"]) / float(st["fga"]))
                sec.append(("TC", f"{_fmt_int(st['fgm'])}/{_fmt_int(st['fga'])}", fg_p))
            elif st["fg_pct"] is not None:
                sec.append(("TC%", _fmt_pct(st["fg_pct"]), ""))

            if st["fg3m"] is not None and st["fg3a"] is not None:
                t3_p = _fmt_pct(st["fg3_pct"])
                if not t3_p and float(st["fg3a"] or 0) > 0:
                    t3_p = _fmt_pct(float(st["fg3m"]) / float(st["fg3a"]))
                sec.append(("T3", f"{_fmt_int(st['fg3m'])}/{_fmt_int(st['fg3a'])}", t3_p))
            elif st["fg3_pct"] is not None:
                sec.append(("T3%", _fmt_pct(st["fg3_pct"]), ""))

            if st["ftm"] is not None and st["fta"] is not None:
                ft_p = _fmt_pct(st["ft_pct"])
                if not ft_p and float(st["fta"] or 0) > 0:
                    ft_p = _fmt_pct(float(st["ftm"]) / float(st["fta"]))
                sec.append(("TL", f"{_fmt_int(st['ftm'])}/{_fmt_int(st['fta'])}", ft_p))
            elif st["ft_pct"] is not None:
                sec.append(("TL%", _fmt_pct(st["ft_pct"]), ""))

            if st["stl"] is not None:
                sec.append(("ROB", _fmt_int(st["stl"]), "robos"))
            if st["blk"] is not None:
                sec.append(("TAP", _fmt_int(st["blk"]), "tapones"))
            if st["tov"] is not None and len(sec) < 5:
                sec.append(("PÉR", _fmt_int(st["tov"]), "pérdidas"))
            if st["ts_pct"] is not None and len(sec) < 5:
                sec.append(("TS%", _fmt_pct(st["ts_pct"]), "eficiencia"))
            if st["gmsc"] is not None and len(sec) < 5:
                try:
                    gv = f"{float(st['gmsc']):.1f}".replace(".", ",")
                except Exception:
                    gv = str(st["gmsc"])
                sec.append(("GmSc", gv, "valoración"))
            sec = sec[:5]

            if sec:
                sy0, sy1 = 1284, 1412
                d.rounded_rectangle([SM, sy0, SW - SM, sy1], radius=20, fill=SOFT_BG, outline=LINE, width=2)
                cw = (SW - 2 * SM) / len(sec)
                for idx, (slbl, sval, ssub) in enumerate(sec):
                    if idx > 0:
                        lx = int(SM + idx * cw)
                        d.line([(lx, sy0 + 22), (lx, sy1 - 22)], fill=LINE, width=1)
                    cx = int(SM + (idx + 0.5) * cw)
                    _draw_centered(d, cx, sy0 + 16, slbl, _font(19, bold=True), MUTED)
                    _draw_centered(d, cx, sy0 + 44, sval, _font(32, bold=True), INK)
                    if ssub:
                        _draw_centered(d, cx, sy0 + 88, ssub, _font(18), MUTED)

            by0, by1 = (1432, 1536) if sec else (1292, 1440)
        else:
            # Fallback si no hubiera stats numéricas todavía
            d.rounded_rectangle([SM, 1084, SW - SM, 1280], radius=22, fill=SOFT_BG, outline=LINE, width=2)
            d.text((SM + 34, 1112), "RESUMEN DE LA ACTUACIÓN", font=_font(21, bold=True), fill=MUTED)
            fs_l = _font(42, bold=True, serif=True)
            ly = 1158
            for ln in _wrap(d, str(mvp.get("score_line") or "Actuación destacada"), fs_l, SW - 2 * SM - 68, 2):
                d.text((SM + 34, ly), ln, font=fs_l, fill=INK)
                ly += 50
            by0, by1 = 1316, 1450

        # Barra de contexto (marcador final + 2.º mejor de la noche)
        d.rounded_rectangle([SM, by0, SW - SM, by1], radius=18, fill=CARD_BG, outline=LINE, width=2)
        d.rounded_rectangle([SM, by0 + 18, SM + 6, by1 - 18], radius=3, fill=ACCENT)

        badges = []
        pts_v, reb_v, ast_v = st["pts"], st["reb"], st["ast"]
        try:
            dd_cnt = sum(1 for v in (pts_v, reb_v, ast_v, st["stl"], st["blk"]) if v is not None and float(v) >= 10)
            if dd_cnt >= 3:
                badges.append("TRIPLE-DOBLE")
            elif dd_cnt == 2:
                badges.append("DOBLE-DOBLE")
        except Exception:
            pass

        top_ctx = f"Final: {game_score}" if game_score else str(mvp.get("score_line") or "Actuación destacada")
        if badges:
            top_ctx = f"{badges[0]}  ·  {top_ctx}"
        d.text((SM + 26, by0 + 19), _fit(d, top_ctx, _font(24, bold=True), SW - 2 * SM - 50), font=_font(24, bold=True), fill=INK)

        ru = data.get("runner_up") or {}
        if isinstance(ru, dict) and ru.get("name"):
            rst = _extract_mvp_stats(ru)
            rparts = [f"{_fmt_int(rst[k])} {lbl}" for k, lbl in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST")) if rst[k] is not None]
            ru_line = f"2.º mejor: {ru['name']} ({ru.get('team', '')})" + (f"  ·  {', '.join(rparts)}" if rparts else "")
        else:
            sl_txt = str(mvp.get("score_line") or "").strip()
            ru_line = sl_txt if (sl_txt and sl_txt not in top_ctx) else "Boxscore completo y contexto de la jornada en la web"
        d.text((SM + 26, by0 + 58), _fit(d, ru_line, _font(22), SW - 2 * SM - 50), font=_font(22), fill=MUTED)

        p1 = out_dir / "story_01_mvp.jpg"
        _save_jpg(img, p1)
        items.append({
            "file": p1.name,
            "title": "MVP de la noche",
            "sticker": "Encuesta abajo: «¿MVP justo?» (Sí / Otro) o slider 🔥",
            "link_path": f"/nba/{target_date}/index.html",
        })

    # Story 2: Marcadores de la jornada (KPIs + %TC + líderes por partido)
    if games:
        img, d = _base("RESULTADOS DE LA JORNADA", f"{len(games)} partidos")
        d.text((SM, 302), "Así cerró la noche", font=_font(54, bold=True, serif=True), fill=INK)

        # KPIs agregados de la jornada
        max_pts_g, max_pts_val = None, -1
        max_dif_g, max_dif_val = None, -1
        close_cnt, ot_cnt, sum_pts = 0, 0, 0
        for g in games:
            a_sc, h_sc = _to_int(g.get("away_score")), _to_int(g.get("home_score"))
            tot = a_sc + h_sc
            dif = abs(a_sc - h_sc)
            sum_pts += tot
            if tot > max_pts_val:
                max_pts_val, max_pts_g = tot, g
            if dif > max_dif_val:
                max_dif_val, max_dif_g = dif, g
            if 0 < dif <= 5:
                close_cnt += 1
            st_txt = str(g.get("status_text") or "").upper()
            if "OT" in st_txt or "PRÓR" in st_txt or "PROR" in st_txt:
                ot_cnt += 1

        avg_pts = int(round(sum_pts / len(games)))
        hi_lbl = f"{max_pts_g.get('away','')}-{max_pts_g.get('home','')}" if max_pts_g else ""
        df_win = ""
        if max_dif_g:
            df_win = str(max_dif_g.get("away","") if _to_int(max_dif_g.get("away_score")) >= _to_int(max_dif_g.get("home_score")) else max_dif_g.get("home",""))
        kpi_tiles = [
            ("PARTIDOS", str(len(games)), INK, f"med. {avg_pts} pts"),
            ("MÁS ANOT.", str(max_pts_val) if max_pts_val >= 0 else "—", ACCENT, hi_lbl),
            ("PRÓRROGAS" if ot_cnt else "AJUSTADOS", str(ot_cnt if ot_cnt else close_cnt), GREEN if (ot_cnt or close_cnt) else INK, "OT jugadas" if ot_cnt else "dif. ≤ 5 pts"),
            ("MAYOR DIF.", f"+{max_dif_val}" if max_dif_val >= 0 else "—", INK, f"ganó {df_win}" if df_win else ""),
        ]
        _draw_kpi_row(img, d, kpi_tiles, y0=376, h=106, gap=14)

        shown = games[:12]
        rem = max(0, len(games) - len(shown))
        top_y = 502
        bot_y = 1496 if rem else 1532
        gap = 12 if len(shown) <= 10 else 9
        rh = min(114, max(66, (bot_y - top_y - gap * (len(shown) - 1)) // len(shown)))
        y = top_y
        compact = rh < 84

        for g in shown:
            d.rounded_rectangle([SM, y, SW - SM, y + rh], radius=16, fill=CARD_BG, outline=LINE, width=2)
            a_sc, h_sc = _to_int(g.get("away_score")), _to_int(g.get("home_score"))
            a_win, h_win = a_sc > h_sc, h_sc > a_sc
            dif = abs(a_sc - h_sc)
            st_txt = str(g.get("status_text") or "").upper()
            is_ot = ("OT" in st_txt) or ("PRÓR" in st_txt) or ("PROR" in st_txt)

            f_tm = _font(24 if compact else 28, bold=True)
            f_sc = _font(29 if compact else 36, bold=True, serif=True)
            ly1 = y + (7 if compact else 14)

            away_code = str(g.get("away") or "")
            home_code = str(g.get("home") or "")
            d.text((SM + 26, ly1 + 3), away_code, font=f_tm, fill=INK if a_win else MUTED)
            d.text((SM + 132, ly1 - 2), str(a_sc), font=f_sc, fill=ACCENT if a_win else MUTED)

            hs = str(h_sc)
            d.text((SW - SM - 132 - d.textlength(hs, font=f_sc), ly1 - 2), hs, font=f_sc, fill=ACCENT if h_win else MUTED)
            d.text((SW - SM - 26 - d.textlength(home_code, font=f_tm), ly1 + 3), home_code, font=f_tm, fill=INK if h_win else MUTED)

            # Centro: guión + badge compacto (OT / +dif)
            mid_txt = "OT" if is_ot else (f"dif. {dif}" if dif else "–")
            mid_bg = ACCENT if is_ot else (GREEN if 0 < dif <= 5 else SOFT_BG)
            mid_fg = "#FFFFFF" if (is_ot or 0 < dif <= 5) else MUTED
            f_mid = _font(15 if compact else 17, bold=True)
            mw = int(d.textlength(mid_txt, font=f_mid)) + 22
            mh = 24 if compact else 28
            mx = (SW - mw) // 2
            my = ly1 + (4 if compact else 7)
            d.rounded_rectangle([mx, my, mx + mw, my + mh], radius=mh // 2, fill=mid_bg)
            d.text((mx + 11, my + (mh - (15 if compact else 17)) // 2 - 2), mid_txt, font=f_mid, fill=mid_fg)

            # Línea secundaria: % TC + líder de cada equipo
            a_fg = _fmt_pct(g.get("away_fg_pct"))
            h_fg = _fmt_pct(g.get("home_fg_pct"))
            a_top = _top_player_short(g.get("away_top2"))
            h_top = _top_player_short(g.get("home_top2"))
            l_parts = [x for x in (f"TC {a_fg}" if a_fg else "", a_top) if x]
            r_parts = [x for x in (h_top, f"TC {h_fg}" if h_fg else "") if x]
            if l_parts or r_parts:
                if not compact:
                    d.line([(SM + 24, y + 58), (SW - SM - 24, y + 58)], fill="#EAE2D4", width=1)
                ly2 = y + (40 if compact else 65)
                f_sub = _font(16 if compact else 19)
                half_w = (SW - 2 * SM) // 2 - 36
                if l_parts:
                    lt = _fit(d, "  ·  ".join(l_parts), f_sub, half_w)
                    d.text((SM + 26, ly2), lt, font=f_sub, fill=INK if a_win else MUTED)
                if r_parts:
                    rt = _fit(d, "  ·  ".join(r_parts), f_sub, half_w)
                    d.text((SW - SM - 26 - d.textlength(rt, font=f_sub), ly2), rt, font=f_sub, fill=INK if h_win else MUTED)
            y += rh + gap

        if rem:
            _draw_centered(d, SW // 2, 1506, f"+{rem} partido(s) más con boxscore completo en la web", _font(19, bold=True), MUTED)

        p2 = out_dir / "story_02_resultados.jpg"
        _save_jpg(img, p2)
        items.append({
            "file": p2.name,
            "title": "Resultados de la jornada",
            "sticker": "Sticker de Enlace abajo → boxscores completos en web",
            "link_path": f"/nba/{target_date}/index.html",
        })
    return items


def _to_int(val: Any) -> int:
    try:
        return int(round(float(str(val).strip())))
    except Exception:
        return 0


def _fmt_dec(val: Any, dec: int = 1) -> str:
    try:
        return f"{float(str(val).strip().replace(',', '.')):.{dec}f}".replace(".", ",")
    except Exception:
        return ""


def _fmt_diff(val: Any) -> str:
    if val is None or val == "":
        return "—"
    try:
        n = float(str(val).strip().replace("−", "-").replace("+", "").replace(",", "."))
        if n > 0:
            return f"+{n:.1f}".replace(".", ",")
        if n < 0:
            return f"−{abs(n):.1f}".replace(".", ",")
        return "0,0"
    except Exception:
        return str(val).strip()


def _parse_cmp_val(val: Any, mode: str) -> float | None:
    s = str(val or "").strip().upper().replace("−", "-")
    if not s or s in ("—", "-"):
        return None
    if mode == "rank":
        m = re.search(r"(\d+)", s)
        return float(m.group(1)) if m else None
    if mode == "record":
        m = re.search(r"(\d+)\s*[-–]\s*(\d+)", s)
        if not m:
            return None
        w, l = int(m.group(1)), int(m.group(2))
        return w / (w + l) if (w + l) > 0 else None
    if mode == "streak":
        m = re.search(r"([WLGP]|V|D)\s*(\d+)", s)
        if not m:
            return None
        ch, n = m.group(1), int(m.group(2))
        if ch in ("W", "G", "V"):
            return float(n)
        return float(-n)
    try:
        return float(s.replace("+", "").replace(",", "."))
    except Exception:
        return None


def _cmp_pair(away_val: Any, home_val: Any, mode: str = "num", lower_better: bool = False) -> tuple[bool, bool]:
    a = _parse_cmp_val(away_val, mode)
    h = _parse_cmp_val(home_val, mode)
    if a is None or h is None or a == h:
        return False, False
    if lower_better:
        return a < h, h < a
    return a > h, h > a


def _short_name(full: str) -> str:
    parts = " ".join(str(full or "").split()).split()
    if not parts:
        return ""
    if len(parts) == 1:
        return parts[0]
    if parts[-1].upper() in ("JR", "JR.", "SR", "SR.", "II", "III", "IV") and len(parts) >= 3:
        return f"{parts[-2]} {parts[-1]}"
    return parts[-1]


def _top_player_short(top_list: Any) -> str:
    if not top_list:
        return ""
    item = top_list[0] if isinstance(top_list, list) else top_list
    if isinstance(item, dict):
        nm = str(item.get("short_name") or _short_name(str(item.get("name") or "")))
        pts = item.get("pts", item.get("points"))
        reb = item.get("reb", item.get("rebounds"))
        ast = item.get("ast", item.get("assists"))
        if pts is not None and reb is not None and ast is not None:
            return f"{nm} {_to_int(pts)}-{_to_int(reb)}-{_to_int(ast)}"
        if pts is not None:
            return f"{nm} {_to_int(pts)} pts"
        line = str(item.get("line") or item.get("score_line") or "").strip()
        return f"{nm} {line}".strip()
    return str(item).strip()


def _is_es_prime_tip(tipoff: str) -> bool:
    m = re.match(r"^\s*(\d{1,2}):(\d{2})", str(tipoff or ""))
    if not m:
        return False
    hh = int(m.group(1))
    return 17 <= hh <= 23


def _draw_kpi_row(
    img: Image.Image,
    d: ImageDraw.ImageDraw,
    tiles: list[tuple[str, str, str, str]],
    y0: int,
    h: int = 110,
    gap: int = 14,
) -> None:
    n = max(1, len(tiles))
    tw = (SW - 2 * SM - (n - 1) * gap) // n
    for i, (lbl, val, col, sub) in enumerate(tiles):
        tx0 = SM + i * (tw + gap)
        tx1 = tx0 + tw
        d.rounded_rectangle([tx0, y0, tx1, y0 + h], radius=18, fill=CARD_BG, outline=LINE, width=2)
        cx = (tx0 + tx1) // 2
        _draw_centered(d, cx, y0 + 12, _fit(d, lbl, _font(17, bold=True), tw - 16), _font(17, bold=True), MUTED)
        vfs = 44 if len(str(val)) <= 4 else 34
        _draw_centered(d, cx, y0 + 34, _fit(d, str(val), _font(vfs, bold=True, serif=True), tw - 16), _font(vfs, bold=True, serif=True), col)
        if sub:
            _draw_centered(d, cx, y0 + h - 28, _fit(d, sub, _font(16, bold=True), tw - 14), _font(16, bold=True), MUTED)


def _find_team_game(games: list[dict[str, Any]], team: str) -> tuple[str, str]:
    t = str(team or "").upper()
    for g in games:
        a = str(g.get("away") or "").upper()
        h = str(g.get("home") or "").upper()
        tip = str(g.get("tipoff_cet") or g.get("tipoff") or "").strip()
        if t and t == a:
            return h, tip
        if t and t == h:
            return a, tip
    return "", ""


def _build_previa_stories(target_date: str, out_dir: Path, offline: bool) -> list[dict[str, str]]:
    data = json.loads((CONTENT_DIR / "nba" / "_previews" / target_date / "previa.json").read_text(encoding="utf-8"))
    games = data.get("games") or []
    feat = data.get("featured") or (games[0] if games else {})
    if not games and not feat:
        return []
    dlabel = str(data.get("display_date_es") or target_date)
    n_games = int(data.get("games_count") or len(games))
    img, d = _base("LA PREVIA · HOY EN NBA", dlabel)
    d.text((SM, 300), "Partido destacado", font=_font(52, bold=True, serif=True), fill=INK)
    d.text((SW - SM - d.textlength(f"{n_games} partidos", font=_font(24, bold=True)), 318), f"{n_games} partidos", font=_font(24, bold=True), fill=MUTED)

    if feat:
        cx0, cy0, cx1, cy1 = SM, 376, SW - SM, 976
        d.rounded_rectangle([cx0, cy0, cx1, cy1], radius=26, fill=CARD_BG, outline=LINE, width=2)
        tip = f"{feat.get('tipoff_cet', '')} {feat.get('tz_label', 'CET')}".strip()
        prime = _is_es_prime_tip(str(feat.get("tipoff_cet") or ""))
        pw = _pill(d, cx0 + 30, cy0 + 24, tip or "HOY", ACCENT, "#FFFFFF", _font(21, bold=True), 18, 38)
        ar_n = _parse_cmp_val(feat.get("away_rank"), "rank")
        hr_n = _parse_cmp_val(feat.get("home_rank"), "rank")
        if ar_n and hr_n and ar_n <= 8 and hr_n <= 8:
            _pill(d, cx0 + 42 + pw, cy0 + 24, "DUELO DE PLAYOFFS", SOFT_BG, GREEN, _font(18, bold=True), 16, 38)
        elif prime:
            _pill(d, cx0 + 42 + pw, cy0 + 24, "HORARIO ESPAÑA", SOFT_BG, GREEN, _font(18, bold=True), 16, 38)

        ay = str(feat.get("away") or "").upper()
        hm = str(feat.get("home") or "").upper()
        fm = _font(76, bold=True, serif=True)
        match = f"{ay}  @  {hm}"
        _draw_centered(d, SW // 2, cy0 + 78, match, fm, INK)
        an = _fit(d, str(feat.get("away_name") or ay), _font(24, bold=True), 390)
        hn = _fit(d, str(feat.get("home_name") or hm), _font(24, bold=True), 390)
        d.text((cx0 + 34, cy0 + 168), an, font=_font(24, bold=True), fill=MUTED)
        d.text((cx1 - 34 - d.textlength(hn, font=_font(24, bold=True)), cy0 + 168), hn, font=_font(24, bold=True), fill=MUTED)
        d.line([(cx0 + 30, cy0 + 212), (cx1 - 30, cy0 + 212)], fill=LINE, width=2)

        def _fmt_rk(v: Any) -> str:
            r = _parse_cmp_val(v, "rank")
            return f"#{int(r)}" if r else (str(v).strip() or "—")

        rows = [
            ("RÉCORD", str(feat.get("away_record") or "—"), str(feat.get("home_record") or "—"), "record", False),
            ("PUESTO CONF.", _fmt_rk(feat.get("away_rank")), _fmt_rk(feat.get("home_rank")), "rank", True),
            ("DIF. PUNTOS", _fmt_diff(feat.get("away_diff")), _fmt_diff(feat.get("home_diff")), "num", False),
            ("ÚLTIMOS 10", str(feat.get("away_l10") or "—"), str(feat.get("home_l10") or "—"), "record", False),
            ("RACHA", str(feat.get("away_streak") or "—"), str(feat.get("home_streak") or "—"), "streak", False),
        ]
        ry = cy0 + 228
        for lbl, av, hv, mode, low_b in rows:
            a_ok, h_ok = _cmp_pair(feat.get(f"away_{ {'record':'record' if lbl=='RÉCORD' else 'l10','rank':'rank','num':'diff','streak':'streak'}[mode] }"), feat.get(f"home_{ {'record':'record' if lbl=='RÉCORD' else 'l10','rank':'rank','num':'diff','streak':'streak'}[mode] }"), mode=mode, lower_better=low_b)
            d.rounded_rectangle([cx0 + 26, ry, cx1 - 26, ry + 52], radius=14, fill=SOFT_BG)
            fv = _font(28, bold=True)
            d.text((cx0 + 50, ry + 11), av, font=fv, fill=GREEN if a_ok else INK)
            d.text((cx1 - 50 - d.textlength(hv, font=fv), ry + 11), hv, font=fv, fill=GREEN if h_ok else INK)
            _draw_centered(d, SW // 2, ry + 15, lbl, _font(19, bold=True), MUTED)
            ry += 62

        _draw_centered(d, SW // 2, cy1 - 42, "Comparativa de temporada  ·  ¿Quién se lo lleva esta noche?", _font(20, bold=True), MUTED)

    others = [g for g in games if g.get("game_id") != feat.get("game_id")]
    if others:
        shown_o = others[:6]
        rem_o = max(0, len(others) - len(shown_o))
        d.text((SM, 1002), f"RESTO DE LA JORNADA ({len(others)} PARTIDOS)", font=_font(21, bold=True), fill=MUTED)
        oy = 1038
        row_h = 70 if rem_o else 74
        ogap = 8 if rem_o else 9
        for g in shown_o:
            d.rounded_rectangle([SM, oy, SW - SM, oy + row_h], radius=14, fill=SOFT_BG, outline=LINE, width=1)
            ay_c = str(g.get("away") or "").upper()
            hm_c = str(g.get("home") or "").upper()
            ar = f"#{int(_parse_cmp_val(g.get('away_rank'), 'rank'))}" if _parse_cmp_val(g.get("away_rank"), "rank") else ""
            hr = f"#{int(_parse_cmp_val(g.get('home_rank'), 'rank'))}" if _parse_cmp_val(g.get("home_rank"), "rank") else ""
            mt = f"{ay_c} @ {hm_c}"
            d.text((SM + 24, oy + 10), mt, font=_font(26, bold=True), fill=INK)
            if ar or hr:
                rk_txt = f"{ar or '—'} vs {hr or '—'}"
                d.text((SM + 34 + d.textlength(mt, font=_font(26, bold=True)), oy + 15), rk_txt, font=_font(18, bold=True), fill=MUTED)

            a_sub = " · ".join(x for x in (str(g.get("away_record") or ""), f"L10 {g['away_l10']}" if g.get("away_l10") else "", str(g.get("away_streak") or "")) if x)
            h_sub = " · ".join(x for x in (str(g.get("home_record") or ""), f"L10 {g['home_l10']}" if g.get("home_l10") else "", str(g.get("home_streak") or "")) if x)
            sub_line = _fit(d, f"{a_sub}  |  {h_sub}".strip(" |"), _font(17), SW - 2 * SM - 220)
            d.text((SM + 24, oy + (42 if row_h == 70 else 44)), sub_line, font=_font(17), fill=MUTED)

            tp_raw = str(g.get("tipoff_cet") or "").strip()
            tp_lbl = f"{tp_raw} {g.get('tz_label', 'CET')}".strip()
            tp_bg = GREEN if _is_es_prime_tip(tp_raw) else CARD_BG
            tp_fg = "#FFFFFF" if _is_es_prime_tip(tp_raw) else ACCENT
            f_tp = _font(19, bold=True)
            tw = int(d.textlength(tp_lbl, font=f_tp)) + 26
            d.rounded_rectangle([SW - SM - 18 - tw, oy + (row_h - 36) // 2, SW - SM - 18, oy + (row_h + 36) // 2], radius=18, fill=tp_bg, outline=LINE if tp_bg == CARD_BG else None, width=1)
            d.text((SW - SM - 18 - tw + 13, oy + (row_h - 19) // 2 - 2), tp_lbl, font=f_tp, fill=tp_fg)
            oy += row_h + ogap
        if rem_o:
            _draw_centered(d, SW // 2, 1506, f"+{rem_o} partido(s) más con horarios y dinámicas en la web", _font(19, bold=True), MUTED)

    p1 = out_dir / "story_01_previa.jpg"
    _save_jpg(img, p1)
    return [{
        "file": p1.name,
        "title": "Partido destacado de la noche",
        "sticker": f"Encuesta abajo: «¿Quién gana?» ({feat.get('away', 'Visitante')} / {feat.get('home', 'Local')})",
        "link_path": f"/nba/previa/{target_date}/index.html",
    }]


def _build_parte_stories(target_date: str, out_dir: Path, offline: bool) -> list[dict[str, str]]:
    data = json.loads((CONTENT_DIR / "nba" / "_parte" / target_date / "parte.json").read_text(encoding="utf-8"))
    cnt = data.get("counts") or {}
    hero = data.get("hero_player") or data.get("hero") or {}
    games = data.get("games") or []
    returned = data.get("returned") or data.get("returns") or data.get("exits") or []

    all_p: list[dict[str, Any]] = []
    for g in games:
        a_t, h_t = str(g.get("away") or "").upper(), str(g.get("home") or "").upper()
        tip = str(g.get("tipoff_cet") or g.get("tipoff") or "").strip()
        for pl in g.get("away_injuries") or []:
            cp = dict(pl); cp["_opp"] = h_t; cp["_tip"] = tip; all_p.append(cp)
        for pl in g.get("home_injuries") or []:
            cp = dict(pl); cp["_opp"] = a_t; cp["_tip"] = tip; all_p.append(cp)

    n_new = sum(1 for pl in all_p if pl.get("delta") == "new")
    n_chg = sum(1 for pl in all_p if pl.get("delta") == "changed")
    n_out = int(cnt.get("out") if cnt.get("out") is not None else sum(1 for pl in all_p if pl.get("status_key") in ("out", "suspended")))
    n_watch = int(cnt.get("watch") if cnt.get("watch") is not None else sum(1 for pl in all_p if pl.get("status_key") not in ("out", "suspended")))
    n_ret = int(cnt.get("returned") if cnt.get("returned") is not None else len(returned))
    n_games = int(cnt.get("games") or len(games))

    img, d = _base("PARTE MÉDICO · 19:00", str(data.get("display_date_es") or target_date))
    d.text((SM, 300), "Radiografía de bajas", font=_font(52, bold=True, serif=True), fill=INK)

    has_ret_info = ("returned" in cnt) or bool(returned)
    kpi_tiles = [
        ("BAJAS", str(n_out), ACCENT, "confirmadas"),
        ("EN DUDA", str(n_watch), AMBER, "GTD / duda"),
        ("NOVEDADES", str(n_new + n_chg), INK, f"{n_new} nuevas · {n_chg} camb." if (n_new or n_chg) else "vs corte previo"),
        ("ALTAS" if has_ret_info else "PARTIDOS", str(n_ret if has_ret_info else n_games), GREEN if has_ret_info else INK, f"{n_games} part. hoy" if has_ret_info else "juegan hoy"),
    ]
    _draw_kpi_row(img, d, kpi_tiles, y0=372, h=108, gap=14)

    if hero.get("name"):
        hx0, hy0, hx1, hy1 = SM, 502, SW - SM, 938
        d.rounded_rectangle([hx0, hy0, hx1, hy1], radius=26, fill=CARD_BG, outline=LINE, width=2)
        h_team = str(hero.get("team") or "").upper()
        _draw_centered(d, hx1 - 190, hy0 + 128, h_team, _font(148, bold=True, serif=True), "#EFE8DA")

        bg = ACCENT if "BAJA" in str(hero.get("status_es")) or "SANCI" in str(hero.get("status_es")) else AMBER
        pw = _pill(d, hx0 + 30, hy0 + 26, str(hero.get("status_es") or "EN PARTE"), bg, "#FFFFFF", _font(20, bold=True), 16, 38)
        d_es = str(hero.get("delta_es") or "").strip()
        if d_es and "sin cambio" not in d_es.lower():
            _pill(d, hx0 + 42 + pw, hy0 + 26, _fit(d, d_es.upper(), _font(17, bold=True), 220), SOFT_BG, GREEN if "alta" in d_es.lower() else ACCENT, _font(17, bold=True), 14, 38)

        hy = hy0 + 82
        fn = _font(46, bold=True, serif=True)
        for ln in _wrap(d, str(hero["name"]), fn, 495, 2):
            d.text((hx0 + 30, hy), ln, font=fn, fill=INK); hy += 52
        h_opp, h_tip = _find_team_game(games, h_team)
        meta = "  ·  ".join(x for x in (h_team, f"vs {h_opp}" if h_opp else "", f"{h_tip} CET" if h_tip else "") if x)
        d.text((hx0 + 30, hy + 4), meta, font=_font(22, bold=True), fill=ACCENT)
        hy += 44
        for ln in _wrap(d, str(hero.get("reason_es") or ""), _font(23), 495, 2):
            d.text((hx0 + 30, hy), ln, font=_font(23), fill=INK); hy += 31

        # Mini tarjetas de medias del destacado
        hst = hero.get("stats") if isinstance(hero.get("stats"), dict) else {}
        mini = []
        for k, lbl in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST")):
            if hst.get(k) is not None:
                mini.append((lbl, _fmt_dec(hst[k])))
        if not mini and hero.get("impact_score"):
            mini.append(("IMPACTO", _fmt_dec(hero["impact_score"])))
        if mini:
            my0, mh, mgap = hy1 - 102, 76, 12
            mtw = 152
            for idx, (mlbl, mval) in enumerate(mini[:3]):
                mx0 = hx0 + 30 + idx * (mtw + mgap)
                d.rounded_rectangle([mx0, my0, mx0 + mtw, my0 + mh], radius=14, fill=SOFT_BG, outline=LINE, width=1)
                _draw_centered(d, mx0 + mtw // 2, my0 + 9, mlbl, _font(15, bold=True), MUTED)
                _draw_centered(d, mx0 + mtw // 2, my0 + 31, mval, _font(31, bold=True, serif=True), INK)

        rgba = _load_fixed_cutout(
            str(hero.get("name") or ""),
            team=h_team,
            espn_id=hero.get("espn_id") or "",
            nba_id=hero.get("nba_person_id") or hero.get("person_id") or "",
            headshot_file=str(hero.get("headshot_file") or ""),
            headshot_rel=str(hero.get("headshot_rel") or ""),
            offline=offline,
        )
        if rgba is not None:
            _paste_bottom_center(img, rgba, (hx1 - 388, hy0 + 24, hx1 - 14, hy1))

    others_p = [pl for pl in all_p if pl.get("name") != hero.get("name")]
    others_p.sort(key=lambda x: (0 if x.get("delta") in ("new", "changed") else 1, x.get("status_prio", 9), -float(x.get("impact_score") or 0.0)))
    if others_p:
        d.text((SM, 962), f"OTROS NOMBRES CLAVE ({len(others_p)} MÁS EN EL PARTE)", font=_font(21, bold=True), fill=MUTED)
        y = 998
        for pl in others_p[:5]:
            d.rounded_rectangle([SM, y, SW - SM, y + 76], radius=15, fill=CARD_BG, outline=LINE, width=2)
            bg = ACCENT if pl.get("status_key") in ("out", "suspended") else AMBER
            pw = _pill(d, SM + 18, y + 20, str(pl.get("status_es") or ""), bg, "#FFFFFF", _font(16, bold=True), 13, 34)
            tx = SM + 32 + pw
            pl_st = pl.get("stats") if isinstance(pl.get("stats"), dict) else {}
            r_badge = ""
            if pl_st.get("pts") is not None:
                r_badge = f"{_fmt_dec(pl_st['pts'])} PTS"
            elif pl.get("_tip"):
                r_badge = f"{pl['_tip']} CET"
            rw = int(d.textlength(r_badge, font=_font(19, bold=True))) if r_badge else 0
            if r_badge:
                d.text((SW - SM - 22 - rw, y + 14), r_badge, font=_font(19, bold=True), fill=ACCENT if pl_st.get("pts") is not None else MUTED)
            max_nw = SW - SM - tx - rw - 40
            title = f"{pl.get('name', '')} ({pl.get('team', '')})"
            if pl.get("delta") in ("new", "changed"):
                title += "  · NUEVA" if pl.get("delta") == "new" else "  · CAMBIO"
            d.text((tx, y + 12), _fit(d, title, _font(24, bold=True), max_nw), font=_font(24, bold=True), fill=INK)
            sub_bits = [str(pl.get("reason_es") or "").strip()]
            if pl.get("_opp"):
                sub_bits.append(f"vs {pl['_opp']}")
            if pl.get("_tip") and pl_st.get("pts") is not None:
                sub_bits.append(f"{pl['_tip']} CET")
            d.text((tx, y + 43), _fit(d, "  ·  ".join(x for x in sub_bits if x), _font(18), SW - SM - tx - 22), font=_font(18), fill=MUTED)
            y += 86

    # Barra inferior de salidas / rigor editorial
    by0, by1 = 1438, 1536
    d.rounded_rectangle([SM, by0, SW - SM, by1], radius=18, fill=CARD_BG, outline=LINE, width=2)
    d.rounded_rectangle([SM, by0 + 18, SM + 6, by1 - 18], radius=3, fill=GREEN if returned else ACCENT)
    if returned:
        ret_names = [str(r.get("name") if isinstance(r, dict) else r) for r in returned[:4]]
        d.text((SM + 26, by0 + 18), _fit(d, "Salen del parte: " + ", ".join(ret_names), _font(22, bold=True), SW - 2 * SM - 48), font=_font(22, bold=True), fill=GREEN)
        d.text((SM + 26, by0 + 54), "Datos estructurados ESPN · Sin fechas inventadas ni rumores", font=_font(19), fill=MUTED)
    else:
        d.text((SM + 26, by0 + 18), "Corte automático 19:00 · Solo equipos que juegan hoy", font=_font(22, bold=True), fill=INK)
        d.text((SM + 26, by0 + 54), "Lista completa por partido y cambios frente al corte anterior en la web", font=_font(19), fill=MUTED)

    p1 = out_dir / "story_01_parte.jpg"
    _save_jpg(img, p1)
    return [{
        "file": p1.name,
        "title": "Parte médico 19:00",
        "sticker": "Sticker de Enlace abajo → lista completa por partido",
        "link_path": f"/nba/parte/{target_date}/index.html",
    }]


def _build_oficial_stories(target_date: str, out_dir: Path, offline: bool) -> list[dict[str, str]]:
    data = json.loads((CONTENT_DIR / "nba" / "_oficial" / target_date / "oficial.json").read_text(encoding="utf-8"))
    events = data.get("events") or [{}]
    ev = events[0]
    hero = data.get("hero_player") or data.get("hero") or {}
    kicker = f"{len(events)} MOVIMIENTOS · OFICIAL" if len(events) > 1 else f"{ev.get('badge_es', 'OFICIAL')} · CONFIRMADO"
    img, d = _base(kicker, str(data.get("display_date_es") or target_date[:10]))

    hl = str(data.get("headline") or "Movimiento oficial NBA")
    h_fs = 50 if len(hl) <= 46 else 44
    y = 300
    for ln in _wrap(d, hl, _font(h_fs, bold=True, serif=True), SW - 2 * SM, 3):
        d.text((SM, y), ln, font=_font(h_fs, bold=True, serif=True), fill=INK); y += h_fs + 7

    cy0 = max(436, y + 18)
    cy1 = 988
    d.rounded_rectangle([SM, cy0, SW - SM, cy1], radius=26, fill=CARD_BG, outline=LINE, width=2)
    h_team = str(hero.get("team_dest") or "NBA").upper()
    _draw_centered(d, SW // 2, (cy0 + cy1) // 2 - 110, h_team, _font(200, bold=True, serif=True), "#EFE8DA")

    role_lbl = str(hero.get("role_label") or ev.get("badge_es") or "OFICIAL").upper()
    pw = _pill(d, SM + 28, cy0 + 24, _fit(d, role_lbl, _font(20, bold=True), 340), ACCENT, "#FFFFFF", _font(20, bold=True), 18, 38)
    if h_team and h_team != "NBA":
        _pill(d, SM + 40 + pw, cy0 + 24, h_team, SOFT_BG, INK, _font(20, bold=True), 18, 38)

    if hero.get("name"):
        rgba = _load_fixed_cutout(
            str(hero["name"]),
            team=h_team if h_team != "NBA" else "",
            espn_id=hero.get("espn_id") or "",
            nba_id=hero.get("nba_person_id") or hero.get("person_id") or "",
            headshot_file=str(hero.get("headshot_file") or ""),
            headshot_rel=str(hero.get("headshot_rel") or ""),
            offline=offline,
        )
        if rgba is not None:
            _paste_bottom_center(img, rgba, (SM + 70, cy0 + 68, SW - SM - 70, cy1))
        else:
            _draw_centered(d, SW // 2, (cy0 + cy1) // 2 - 20, _fit(d, str(hero["name"]), _font(54, bold=True, serif=True), SW - 2 * SM - 80), _font(54, bold=True, serif=True), INK)

    # 4 tarjetas de medias del protagonista
    st = hero.get("stats") if isinstance(hero.get("stats"), dict) else {}
    has_nums = any(st.get(k) is not None for k in ("pts", "reb", "ast"))
    if has_nums:
        season_sub = str(st.get("season_tag") or st.get("scope") or "temporada")
        tiles = [
            ("PUNTOS", _fmt_dec(st.get("pts")) or "—", ACCENT, "por partido"),
            ("REBOTES", _fmt_dec(st.get("reb")) or "—", INK, "por partido"),
            ("ASIST.", _fmt_dec(st.get("ast")) or "—", INK, "por partido"),
            ("PARTIDOS", str(_to_int(st.get("gp"))) if st.get("gp") is not None else "—", GREEN, season_sub),
        ]
        _draw_kpi_row(img, d, tiles, y0=1010, h=180, gap=14)
        sy0 = 1212
    else:
        tiles = [
            ("MOVIMIENTO", role_lbl[:14], ACCENT, "confirmado"),
            ("DESTINO", h_team, INK, "equipo NBA"),
        ]
        _draw_kpi_row(img, d, tiles, y0=1010, h=140, gap=16)
        sy0 = 1176

    sy1 = 1396
    d.rounded_rectangle([SM, sy0, SW - SM, sy1], radius=20, fill=SOFT_BG, outline=LINE, width=2)
    d.rounded_rectangle([SM, sy0 + 20, SM + 6, sy1 - 20], radius=3, fill=ACCENT)
    d.text((SM + 28, sy0 + 22), "RESUMEN CONFIRMADO", font=_font(19, bold=True), fill=MUTED)
    lbl_es = str(st.get("label_es") or "").strip()
    if lbl_es:
        d.text((SW - SM - 28 - d.textlength(lbl_es, font=_font(18, bold=True)), sy0 + 22), _fit(d, lbl_es, _font(18, bold=True), 340), font=_font(18, bold=True), fill=ACCENT)
    summ = str(ev.get("summary_es") or "Movimiento oficial verificado sin rumores.")
    ty = sy0 + 58
    for ln in _wrap(d, summ, _font(27, bold=True), SW - 2 * SM - 58, 3):
        d.text((SM + 28, ty), ln, font=_font(27, bold=True), fill=INK); ty += 38

    by0, by1 = 1418, 1536
    d.rounded_rectangle([SM, by0, SW - SM, by1], radius=18, fill=CARD_BG, outline=LINE, width=2)
    if len(events) > 1:
        extra = [str(e.get("headline") or e.get("summary_es") or e.get("badge_es") or "")[:36] for e in events[1:3]]
        d.text((SM + 26, by0 + 20), _fit(d, f"También en este corte (+{len(events)-1}): " + " · ".join(x for x in extra if x), _font(22, bold=True), SW - 2 * SM - 48), font=_font(22, bold=True), fill=INK)
        d.text((SM + 26, by0 + 62), "Registro estructurado oficial · Sin rumores ni especulación", font=_font(19), fill=MUTED)
    else:
        d.text((SM + 26, by0 + 20), "Verificado en registro de transacciones oficiales", font=_font(22, bold=True), fill=INK)
        d.text((SM + 26, by0 + 62), "Cero rumores · Ficha y detalle completo en la web", font=_font(19), fill=MUTED)

    p1 = out_dir / "story_01_oficial.jpg"
    _save_jpg(img, p1)
    return [{
        "file": p1.name,
        "title": "Movimiento oficial",
        "sticker": "Encuesta abajo: «¿Buen movimiento?» (Sí / No)",
        "link_path": f"/nba/oficial/{target_date}/index.html",
    }]


def build_stories(slot: str, target_date: str, offline: bool = False) -> tuple[Path, list[dict[str, str]]]:
    base_map = {
        "daily": CONTENT_DIR / "nba" / target_date / "social" / "stories",
        "previa": CONTENT_DIR / "nba" / "_previews" / target_date / "stories",
        "parte": CONTENT_DIR / "nba" / "_parte" / target_date / "stories",
        "oficial": CONTENT_DIR / "nba" / "_oficial" / target_date / "stories",
    }
    out_dir = base_map[slot]
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("story_*.jpg"):
        old.unlink()
    fn = {
        "daily": _build_daily_stories,
        "previa": _build_previa_stories,
        "parte": _build_parte_stories,
        "oficial": _build_oficial_stories,
    }[slot]
    items = fn(target_date, out_dir, offline)
    (out_dir / "manifest.json").write_text(
        json.dumps({"slot": slot, "date": target_date, "stories": items}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return out_dir, items


def main() -> int:
    ap = argparse.ArgumentParser(description="Genera Historias 9:16 (1080x1920) para Instagram.")
    ap.add_argument("--slot", required=True, choices=("daily", "previa", "parte", "oficial"))
    ap.add_argument("--date", required=True)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    out_dir, items = build_stories(args.slot, args.date, offline=args.offline)
    print(f"OK stories 9:16 ({args.slot}/{args.date}): {len(items)} láminas -> {out_dir}")
    for it in items:
        print(f"  - {it['file']} | {it['title']} | {it['sticker']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
