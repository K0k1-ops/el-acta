from __future__ import annotations

import html
import json
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.config import (
    BRAND_NAME,
    BRAND_TAGLINE,
    NBA_CREDITS_PATH,
    NBA_HEADSHOTS_DIR,
    NBA_MEDIA_DIR,
    PALETTE,
    PHOTO_MODE,
    TIMEZONE_ES,
)

DIAS_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _fecha_es_larga(dt: datetime) -> str:
    return f"{DIAS_ES[dt.weekday()]}, {dt.day} de {MESES_ES[dt.month]} de {dt.year}"


def _esc(val) -> str:
    return html.escape(str(val if val is not None else ""))


def _fmt_pct(val) -> str:
    try:
        return f"{float(val):.1f}%".replace(".", ",")
    except Exception:
        return "0,0%"


def _fmt_pm(val) -> tuple[str, str]:
    try:
        n = int(val)
    except Exception:
        return "0", "pm-zero"
    if n > 0:
        return f"+{n}", "pm-pos"
    if n < 0:
        return f"−{abs(n)}", "pm-neg"
    return "0", "pm-zero"


def _fg_pct_from_player(p: dict) -> float:
    if "fg_pct" in p and p["fg_pct"] is not None:
        return float(p["fg_pct"])
    fg = str(p.get("fg") or "0/0")
    if "/" in fg:
        m, a = fg.split("/", 1)
        try:
            a_i = int(a)
            return round(int(m) / a_i * 100, 1) if a_i else 0.0
        except Exception:
            return 0.0
    return 0.0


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


def _copy_trimmed_asset(src: Path, dst: Path) -> None:
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return
    try:
        from PIL import Image
        with Image.open(src) as raw_im:
            if raw_im.mode in ("RGBA", "LA", "P"):
                rgba = raw_im.convert("RGBA")
                w, h = rgba.size
                alpha = rgba.getchannel("A")
                pts = [(0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0)]
                if sum(1 for px, py in pts if alpha.getpixel((px, py)) < 200) >= 2:
                    bbox = alpha.getbbox()
                    if bbox and (bbox[2] - bbox[0]) >= 40 and (bbox[3] - bbox[1]) >= 40:
                        rgba.crop(bbox).save(dst, format="PNG")
                        return
    except Exception:
        pass
    shutil.copy2(src, dst)


def _resolve_photo(person_id: int, credits: dict, out_dir: Path, team: str = "", name: str = "") -> tuple[str | None, str, str]:
    if PHOTO_MODE == "dorsal" or (not person_id and not name):
        return None, "", ""

    assets_dir = out_dir / "assets"
    try:
        from sports.nba.player_library import resolve_player_photo
        hit = resolve_player_photo(name=name, team=team, nba_person_id=person_id, allow_network=False)
        lp = Path(hit["path"]) if hit.get("path") else None
        if lp and lp.is_file() and lp.stat().st_size > 2000:
            assets_dir.mkdir(parents=True, exist_ok=True)
            dst_name = f"locked_{lp.parent.name.lower()}_{lp.name}"
            dst = assets_dir / dst_name
            _copy_trimmed_asset(lp, dst)
            return f"./assets/{dst.name}", "", ""
    except Exception:
        pass

    if person_id:
        src = NBA_HEADSHOTS_DIR / f"{person_id}.png"
        if src.exists() and src.stat().st_size > 2000:
            assets_dir.mkdir(parents=True, exist_ok=True)
            dst = assets_dir / f"hs_{src.name}"
            _copy_trimmed_asset(src, dst)
            return f"./assets/{dst.name}", "", ""

    info = credits.get(str(person_id)) if person_id else None
    if not isinstance(info, dict):
        return None, "", ""
    fname = info.get("file", "")
    src = NBA_MEDIA_DIR / "players" / fname
    if not fname or not src.exists():
        return None, "", ""
    assets_dir.mkdir(parents=True, exist_ok=True)
    dst = assets_dir / src.name
    shutil.copy2(src, dst)
    credit = f"Foto: {info.get('author', 'Wikimedia Commons')} · {info.get('license', 'CC')}"
    return f"./assets/{src.name}", credit, info.get("source_url", "")


def _avatar_html(person_id: int, name: str, team: str, jersey: str, credits: dict, out_dir: Path, cls: str) -> str:
    url, _, _ = _resolve_photo(person_id, credits, out_dir, team=team, name=name)
    if url:
        extra_cls = " is-cutout" if ("/locked_" in url or "/hs_" in url) else ""
        return f'<div class="{cls} has-photo{extra_cls}"><img src="{_esc(url)}" alt="{_esc(name)}" /></div>'
    dorsal = jersey or "·"
    return f'<div class="{cls} is-dorsal" aria-hidden="true"><span>#{_esc(dorsal)}</span></div>'


def _standings_rows(rows: list[dict]) -> str:
    html_rows = []
    for r in rows[:10]:
        cls = "zone-playin" if r["rank"] == 7 else ""
        delta = int(r.get("rank_delta") or 0)
        if delta > 0:
            trend = f'<span class="trend trend-up" title="Sube {delta} puesto(s)">▲{delta}</span>'
        elif delta < 0:
            trend = f'<span class="trend trend-down" title="Baja {abs(delta)} puesto(s)">▼{abs(delta)}</span>'
        else:
            trend = '<span class="trend trend-flat" title="Se mantiene">—</span>'
        zone_tag = '<span class="tag-pi">PI</span>' if 7 <= r["rank"] <= 10 else ""
        html_rows.append(
            f'<tr class="{cls}">'
            f'<td class="num rank-num">{r["rank"]}</td>'
            f'<td class="trend-cell">{trend}</td>'
            f'<td class="team-cell"><strong>{_esc(r["tricode"])}</strong> {_esc(r["name"])} {zone_tag}</td>'
            f'<td class="num">{r["w"]}-{r["l"]}</td>'
            f'<td class="num">{_esc(r["gb"])}</td>'
            f'<td class="num">{_esc(r["l10"])}</td>'
            f'<td class="num">{_esc(r["streak"])}</td>'
            f'</tr>'
        )
    return "\n".join(html_rows)


def _render_court(quinteto: list[dict], mvp_id: int | None, credits: dict, out_dir: Path) -> str:
    if not quinteto:
        return ""
    guards = [p for p in quinteto if p.get("slot") == "G"]
    forwards = [p for p in quinteto if p.get("slot") == "F"]
    centers = [p for p in quinteto if p.get("slot") == "C"]

    ordered: list[tuple[str, dict]] = []
    if centers:
        ordered.append(("pos-c", centers[0]))
    if len(forwards) >= 1:
        ordered.append(("pos-f1", forwards[0]))
    if len(forwards) >= 2:
        ordered.append(("pos-f2", forwards[1]))
    if len(guards) >= 1:
        ordered.append(("pos-g1", guards[0]))
    if len(guards) >= 2:
        ordered.append(("pos-g2", guards[1]))

    # Si llegara algún slot extra fuera de G/F/C, usar lista segura
    if len(ordered) < len(quinteto):
        used = {p["person_id"] for _, p in ordered}
        leftover = [p for p in quinteto if p["person_id"] not in used]
        slot_classes = ["pos-c", "pos-f1", "pos-f2", "pos-g1", "pos-g2"]
        for p in leftover:
            free = next((sc for sc in slot_classes if all(c != sc for c, _ in ordered)), "pos-g1")
            ordered.append((free, p))

    nodes_html = []
    for pos_cls, p in ordered:
        is_mvp = mvp_id is not None and p["person_id"] == mvp_id
        mvp_cls = " is-mvp" if is_mvp else ""
        mvp_badge = '<span class="c-mvp-badge">MVP</span>' if is_mvp else ""
        flex_mark = "*" if p.get("slot_flex") else ""
        avatar = _avatar_html(
            p["person_id"], p["name"], p["team"], str(p.get("jersey") or ""), credits, out_dir, "c-avatar"
        )
        fg_pct = _fg_pct_from_player(p)
        pm_txt, pm_cls = _fmt_pm(p.get("plus_minus", 0))
        nodes_html.append(
            f'<div class="court-node {pos_cls}{mvp_cls}">'
            f'{mvp_badge}'
            f'{avatar}'
            f'<div class="c-pill">{_esc(p["slot"])}{flex_mark} · {_esc(p["team"])}</div>'
            f'<div class="c-name">{_esc(_short_name(p))}</div>'
            f'<div class="c-stat">{p["pts"]}p · {p["reb"]}r · {p["ast"]}a</div>'
            f'<div class="c-sub">{_fmt_pct(fg_pct)} TC · <span class="{pm_cls}">{pm_txt}</span></div>'
            f'</div>'
        )

    p = PALETTE
    court_svg = f'''
    <svg class="court-svg" viewBox="0 0 400 320" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <rect x="0" y="0" width="400" height="320" fill="{p["court"]}"/>
      <rect x="10" y="10" width="380" height="300" fill="none" stroke="{p["court_line"]}" stroke-width="2"/>
      <!-- Zona / pintura -->
      <rect x="138" y="10" width="124" height="138" fill="{p["paint"]}" stroke="{p["court_line"]}" stroke-width="1.8"/>
      <!-- Círculo de tiro libre -->
      <circle cx="200" cy="148" r="44" fill="none" stroke="{p["court_line"]}" stroke-width="1.6"/>
      <!-- Línea de 3 puntos -->
      <path d="M 38 10 L 38 96 A 174 174 0 0 0 362 96 L 362 10" fill="none" stroke="{p["court_line"]}" stroke-width="1.8"/>
      <!-- Zona restringida -->
      <path d="M 176 38 A 24 24 0 0 0 224 38" fill="none" stroke="{p["court_line"]}" stroke-width="1.5"/>
      <!-- Tablero y aro -->
      <line x1="176" y1="26" x2="224" y2="26" stroke="{p["ink"]}" stroke-width="2.6"/>
      <circle cx="200" cy="36" r="7" fill="none" stroke="{p["accent"]}" stroke-width="2.2"/>
      <!-- Media cancha inferior -->
      <path d="M 154 310 A 46 46 0 0 1 246 310" fill="none" stroke="{p["court_line"]}" stroke-width="1.6"/>
    </svg>'''

    return f'<div class="court-wrap">{court_svg}{"".join(nodes_html)}</div>'


def _render_signals(signals: list[dict], credits: dict, out_dir: Path) -> str:
    if not signals:
        return '<p class="footnote">Sin señales destacadas en esta jornada.</p>'
    cards = []
    for s in signals:
        stype = s.get("type", "")
        if stype in {"compare_score", "compare_pct"}:
            l_cls = "bar-win" if s.get("left_win") else "bar-lose"
            r_cls = "bar-win" if s.get("right_win") else "bar-lose"
            visual = (
                f'<div class="sig-bars">'
                f'  <div class="sig-bar-row">'
                f'    <span class="sb-lbl">{_esc(s["left_label"])}</span>'
                f'    <div class="sb-track"><div class="sb-fill {l_cls}" style="width:{s["left_pct"]}%"></div></div>'
                f'    <span class="sb-val">{_esc(s["left_val"])}</span>'
                f'  </div>'
                f'  <div class="sig-bar-row">'
                f'    <span class="sb-lbl">{_esc(s["right_label"])}</span>'
                f'    <div class="sb-track"><div class="sb-fill {r_cls}" style="width:{s["right_pct"]}%"></div></div>'
                f'    <span class="sb-val">{_esc(s["right_val"])}</span>'
                f'  </div>'
                f'</div>'
            )
            head_media = ""
        else:
            avatar = _avatar_html(
                int(s.get("person_id") or 0),
                s.get("title", ""),
                s.get("team", ""),
                str(s.get("jersey") or ""),
                credits,
                out_dir,
                "sig-avatar",
            )
            head_media = avatar
            bar_pct = float(s.get("bar_pct") or 50)
            visual = (
                f'<div class="sig-meter">'
                f'  <div class="sig-meter-fill" style="width:{bar_pct}%"></div>'
                f'</div>'
            )

        cards.append(
            f'<article class="sig-card">'
            f'  <div class="sig-top">'
            f'    <div class="sig-top-left">'
            f'      <span class="sig-tag">{_esc(s["tag"])}</span>'
            f'      <div class="sig-hero"><strong>{_esc(s["hero"])}</strong><span>{_esc(s["hero_sub"])}</span></div>'
            f'    </div>'
            f'    {head_media}'
            f'  </div>'
            f'  <div class="sig-title">{_esc(s["title"])}</div>'
            f'  <div class="sig-sub">{_esc(s["subtitle"])}</div>'
            f'  {visual}'
            f'</article>'
        )
    return f'<div class="signals-grid">{"".join(cards)}</div>'


def _render_game_card(g: dict, credits: dict, out_dir: Path) -> str:
    a_win = "winner" if g["away_score"] > g["home_score"] else "loser"
    h_win = "winner" if g["home_score"] > g["away_score"] else "loser"
    a_top = g.get("away_top2") or []
    h_top = g.get("home_top2") or []

    rows_html = []
    for i in range(max(len(a_top), len(h_top))):
        lp = a_top[i] if i < len(a_top) else None
        rp = h_top[i] if i < len(h_top) else None

        if lp:
            l_av = _avatar_html(lp["person_id"], lp["name"], lp["team"], str(lp.get("jersey") or ""), credits, out_dir, "m-avatar")
            l_pm, l_pm_cls = _fmt_pm(lp.get("plus_minus", 0))
            l_fg = _fmt_pct(_fg_pct_from_player(lp))
            left_html = (
                f'<div class="duel-p duel-left">'
                f'  {l_av}'
                f'  <div class="duel-info">'
                f'    <div class="duel-name">{_esc(_short_name(lp))}</div>'
                f'    <div class="duel-main">{lp["pts"]}p · {lp["reb"]}r · {lp["ast"]}a</div>'
                f'    <div class="duel-meta">{l_fg} TC · 3P {_esc(lp.get("tp", "0/0"))} · <span class="{l_pm_cls}">{l_pm}</span></div>'
                f'  </div>'
                f'</div>'
            )
        else:
            left_html = '<div class="duel-p"></div>'

        if rp:
            r_av = _avatar_html(rp["person_id"], rp["name"], rp["team"], str(rp.get("jersey") or ""), credits, out_dir, "m-avatar")
            r_pm, r_pm_cls = _fmt_pm(rp.get("plus_minus", 0))
            r_fg = _fmt_pct(_fg_pct_from_player(rp))
            right_html = (
                f'<div class="duel-p duel-right">'
                f'  <div class="duel-info">'
                f'    <div class="duel-name">{_esc(_short_name(rp))}</div>'
                f'    <div class="duel-main">{rp["pts"]}p · {rp["reb"]}r · {rp["ast"]}a</div>'
                f'    <div class="duel-meta">{r_fg} TC · 3P {_esc(rp.get("tp", "0/0"))} · <span class="{r_pm_cls}">{r_pm}</span></div>'
                f'  </div>'
                f'  {r_av}'
                f'</div>'
            )
        else:
            right_html = '<div class="duel-p"></div>'

        rows_html.append(
            f'<div class="duel-row">'
            f'  {left_html}'
            f'  <span class="duel-vs">VS</span>'
            f'  {right_html}'
            f'</div>'
        )

    return (
        f'<article class="game-card">'
        f'  <div class="game-head">'
        f'    <div class="gh-team {a_win}"><span class="gh-code">{_esc(g["away"])}</span><span class="gh-score">{g["away_score"]}</span></div>'
        f'    <span class="gh-final">FINAL</span>'
        f'    <div class="gh-team {h_win} gh-home"><span class="gh-score">{g["home_score"]}</span><span class="gh-code">{_esc(g["home"])}</span></div>'
        f'  </div>'
        f'  <div class="game-duels">{"".join(rows_html)}</div>'
        f'</article>'
    )



def _render_spanish_section(spanish: dict | None, credits: dict, out_dir: Path) -> str:
    if not isinstance(spanish, dict) or not spanish.get("players"):
        return ""
    mode = str(spanish.get("mode") or "none")
    badge = str(spanish.get("badge") or "ESPAÑOLES EN LA NBA")
    hero = spanish.get("hero") if isinstance(spanish.get("hero"), dict) else None
    players = [p for p in (spanish.get("players") or []) if isinstance(p, dict)]
    counts = spanish.get("counts") or {}
    played_n = int(counts.get("played") or 0)
    total_n = int(counts.get("total") or len(players))
    note = str(spanish.get("criteria_note") or "")

    def _dec(val) -> str:
        if val is None:
            return "—"
        return f"{float(val):.1f}".replace(".", ",")

    def _pill_colors(scode: str) -> tuple[str, str]:
        if scode == "injury":
            return "#F1DFDC", "#9E2A2B"
        if scode == "dnp":
            return "#EFE5D2", "#6E5429"
        if scode == "gleague":
            return "#DFE7EF", "#253F5B"
        if scode == "inactive":
            return "#EFE9DC", "#1A1917"
        return "#EFE9DC", "#5C564E"

    def _bar_color(scode: str, won: bool | None) -> str:
        if scode == "played":
            return "#1F4D3A" if won else "#1A1917"
        if scode == "injury":
            return "#9E2A2B"
        if scode == "dnp":
            return "#8A6D3B"
        if scode == "gleague":
            return "#2F4E6F"
        if scode == "inactive":
            return "#5C564E"
        return "#D6CEBF"

    if hero and mode in ("mvp", "single"):
        stripe = "#9E2A2B" if mode == "mvp" else "#1A1917"
        vs_sep = "vs" if hero.get("is_home") else "@"
        res_txt = "VICTORIA" if hero.get("won") else "DERROTA"
        res_col = "#1F4D3A" if hero.get("won") else "#9E2A2B"
        pm = int(hero.get("plus_minus") or 0)
        pm_s = f"+{pm}" if pm > 0 else str(pm)
        av_hero = _avatar_html(
            int(hero.get("person_id") or 0),
            str(hero.get("name") or ""),
            str(hero.get("team") or ""),
            str(hero.get("jersey") or ""),
            credits,
            out_dir,
            "sp-hero-av",
        )
        hero_html = f"""
        <div class="sp-hero" style="border-top:4px solid {stripe};">
          <div class="sp-hero-av-wrap">{av_hero}</div>
          <div class="sp-hero-body">
            <div class="sp-hero-top">
              <span class="sp-badge" style="background:{stripe};color:#FBF9F4;">{_esc(badge)}</span>
              <span class="sp-gmsc">GmSc {_esc(_dec(hero.get("game_score")))}</span>
            </div>
            <div class="sp-hero-name">{_esc(str(hero.get("name") or ""))}</div>
            <div class="sp-hero-meta">{_esc(str(hero.get("team") or ""))} #{_esc(str(hero.get("jersey") or ""))} · {_esc(str(hero.get("pos") or ""))} · {vs_sep} {_esc(str(hero.get("opp") or ""))} ({_esc(str(hero.get("score_line") or ""))}) · <strong style="color:{res_col};">{res_txt}</strong></div>
            <div class="sp-stats-grid">
              <div><strong>{_esc(str(hero.get("pts", 0)))}</strong><span>PTS</span></div>
              <div><strong>{_esc(str(hero.get("reb", 0)))}</strong><span>REB</span></div>
              <div><strong>{_esc(str(hero.get("ast", 0)))}</strong><span>AST</span></div>
              <div><strong>{_esc(str(hero.get("minutes") or "0:00"))}</strong><span>MIN</span></div>
              <div><strong>{_esc(str(hero.get("fg") or "0/0"))}</strong><span>TC</span></div>
            </div>
            <div class="sp-hero-sec">3P {_esc(str(hero.get("tp") or "0/0"))} · TL {_esc(str(hero.get("ft") or "0/0"))} · ROB {_esc(str(hero.get("stl", 0)))} · TAP {_esc(str(hero.get("blk", 0)))} · PÉR {_esc(str(hero.get("tov", 0)))} · +/- {_esc(pm_s)}</div>
          </div>
        </div>"""
        rest = [p for p in players if not (p.get("person_id") == hero.get("person_id") and p.get("name") == hero.get("name"))]
    else:
        summary = str(spanish.get("summary_line") or f"0/{total_n} con minutos en esta jornada")
        hero_html = f"""
        <div class="sp-none">
          <span class="sp-badge" style="background:#EFE9DC;color:#5C564E;">{_esc(badge)}</span>
          <div class="sp-hero-name" style="margin-top:8px;">Noche sin españoles en pista</div>
          <div class="sp-hero-meta">{_esc(summary)}</div>
        </div>"""
        rest = players

    rows_html = []
    for p in rest:
        scode = str(p.get("status_code") or "no_game")
        bc = _bar_color(scode, p.get("won"))
        av_row = _avatar_html(
            int(p.get("person_id") or 0),
            str(p.get("name") or ""),
            str(p.get("team") or ""),
            str(p.get("jersey") or ""),
            credits,
            out_dir,
            "sp-row-av",
        )
        if p.get("played"):
            vs_sep = "vs" if p.get("is_home") else "@"
            res_char = "G" if p.get("won") else "P"
            pm = int(p.get("plus_minus") or 0)
            pm_s = f"+{pm}" if pm > 0 else str(pm)
            sub = f"{res_char} {vs_sep} {p.get('opp', '')} ({p.get('score_line', '')}) · TC {p.get('fg', '0/0')} · 3P {p.get('tp', '0/0')} · +/- {pm_s}"
            right = (
                f'<div class="sp-row-stat"><strong>{_esc(str(p.get("pts", 0)))} PTS · {_esc(str(p.get("reb", 0)))} REB · {_esc(str(p.get("ast", 0)))} AST</strong>'
                f'<span>GmSc {_esc(_dec(p.get("game_score")))} · {_esc(str(p.get("minutes", "0:00")))} min</span></div>'
            )
        else:
            pbg, pfg = _pill_colors(scode)
            sub = str(p.get("status_detail") or "")
            if p.get("opp") and p.get("score_line"):
                vs_sep = "vs" if p.get("is_home") else "@"
                sub = f"{vs_sep} {p.get('opp')} ({p.get('score_line')}) · {sub}" if sub else f"{vs_sep} {p.get('opp')} ({p.get('score_line')})"
            right = f'<span class="sp-pill" style="background:{pbg};color:{pfg};">{_esc(str(p.get("status_label") or "SIN PARTIDO"))}</span>'
        rows_html.append(f"""
        <div class="sp-row" style="border-left:4px solid {bc};">
          <div class="sp-row-av-wrap">{av_row}</div>
          <div class="sp-row-main">
            <div class="sp-row-name">{_esc(str(p.get("name") or ""))} <span>· {_esc(str(p.get("team") or ""))} #{_esc(str(p.get("jersey") or ""))}</span></div>
            <div class="sp-row-sub">{_esc(sub)}</div>
          </div>
          {right}
        </div>""")

    return f"""
    <section class="block" id="espanoles">
      <style>
        .sp-hero,.sp-none,.sp-row {{ background:#FBF9F4; border:1px solid #D6CEBF; }}
        .sp-hero {{ display:flex; gap:18px; padding:18px; margin-bottom:12px; align-items:center; flex-wrap:wrap; }}
        .sp-none {{ text-align:center; padding:20px 16px; margin-bottom:12px; border-top:4px solid #5C564E; }}
        .sp-hero-av-wrap {{ width:84px; height:84px; flex:0 0 84px; border-radius:50%; overflow:hidden; border:2px solid #D6CEBF; background:#EFE9DC; }}
        .sp-row-av-wrap {{ width:46px; height:46px; flex:0 0 46px; border-radius:50%; overflow:hidden; border:1px solid #D6CEBF; background:#EFE9DC; }}
        .sp-hero-av-wrap > *, .sp-row-av-wrap > * {{ width:100%; height:100%; object-fit:cover; display:flex; align-items:center; justify-content:center; border-radius:50%; }}
        .sp-hero-body {{ flex:1; min-width:240px; }}
        .sp-hero-top {{ display:flex; justify-content:space-between; align-items:center; gap:8px; flex-wrap:wrap; margin-bottom:6px; }}
        .sp-badge {{ font-size:0.72rem; font-weight:700; letter-spacing:0.06em; padding:4px 10px; border-radius:4px; font-family:ui-monospace,monospace; }}
        .sp-gmsc {{ font-size:0.78rem; font-weight:700; background:#EFE9DC; color:#1A1917; padding:3px 9px; border-radius:4px; font-family:ui-monospace,monospace; }}
        .sp-hero-name {{ font-family:Georgia,serif; font-size:1.5rem; font-weight:700; color:#1A1917; line-height:1.15; }}
        .sp-hero-meta {{ font-size:0.86rem; color:#5C564E; margin-top:4px; }}
        .sp-stats-grid {{ display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:8px; margin-top:12px; }}
        .sp-stats-grid > div {{ background:#EFE9DC; border:1px solid #D6CEBF; padding:8px 4px; text-align:center; }}
        .sp-stats-grid strong {{ display:block; font-family:Georgia,serif; font-size:1.15rem; color:#1A1917; }}
        .sp-stats-grid span {{ font-size:0.7rem; color:#5C564E; font-weight:700; font-family:ui-monospace,monospace; }}
        .sp-hero-sec {{ margin-top:8px; font-size:0.78rem; color:#5C564E; font-family:ui-monospace,monospace; }}
        .sp-list {{ display:flex; flex-direction:column; gap:8px; }}
        .sp-row {{ display:flex; align-items:center; gap:12px; padding:10px 14px; flex-wrap:wrap; }}
        .sp-row-main {{ flex:1; min-width:200px; }}
        .sp-row-name {{ font-family:Georgia,serif; font-weight:700; font-size:1.02rem; color:#1A1917; }}
        .sp-row-name span {{ font-family:ui-monospace,monospace; font-size:0.78rem; color:#5C564E; font-weight:400; }}
        .sp-row-sub {{ font-size:0.82rem; color:#5C564E; margin-top:2px; }}
        .sp-row-stat {{ text-align:right; }}
        .sp-row-stat strong {{ display:block; font-size:0.9rem; color:#1A1917; }}
        .sp-row-stat span {{ font-size:0.74rem; color:#5C564E; font-family:ui-monospace,monospace; }}
        .sp-pill {{ font-size:0.72rem; font-weight:700; padding:4px 10px; border-radius:4px; font-family:ui-monospace,monospace; letter-spacing:0.04em; }}
      </style>
      <div class="section-kicker">Españoles en la NBA · {played_n}/{total_n} en pista</div>
      {hero_html}
      <div class="sp-list">{"".join(rows_html)}</div>
      <p class="footnote" style="margin-top:8px;">{_esc(note)}</p>
    </section>"""


def render_nba_edition(edition: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    credits = _load_credits()
    now_es = datetime.now(ZoneInfo(TIMEZONE_ES))

    mvp = edition.get("mvp")
    runner = edition.get("runner_up")
    quinteto = edition.get("quinteto", [])
    games = edition.get("games", [])
    signals = edition.get("signals") or []
    standings = edition.get("standings", {"east": [], "west": []})
    upcoming = edition.get("upcoming_cet", [])
    incomplete = edition.get("incomplete_games", 0)

    records_map = {
        r["tricode"]: f'{r["w"]}-{r["l"]}'
        for conf in ("east", "west")
        for r in standings.get(conf, [])
    }

    # MVP section (siempre ganador, sin GmSc ni Índice)
    mvp_section = ""
    if mvp:
        photo_url, credit_text, source_url = _resolve_photo(mvp["person_id"], credits, out_dir)
        if photo_url:
            cap_inner = ""
            if credit_text:
                inner = (
                    f'<a href="{_esc(source_url)}" target="_blank" rel="noopener">{_esc(credit_text)}</a>'
                    if source_url else _esc(credit_text)
                )
                cap_inner = f'<figcaption>{inner}</figcaption>'
            mvp_visual = (
                f'<figure class="mvp-photo">'
                f'<div class="mvp-photo-frame"><img src="{_esc(photo_url)}" alt="{_esc(mvp["name"])}" /></div>'
                f'{cap_inner}'
                f'</figure>'
            )
        else:
            dorsal = mvp.get("jersey") or "·"
            mvp_visual = (
                f'<div class="mvp-dorsal" aria-hidden="true">'
                f'<span class="dorsal-team">{_esc(mvp["team"])}</span>'
                f'<span class="dorsal-num">#{_esc(dorsal)}</span>'
                f'</div>'
            )

        mvp_fg_pct = _fg_pct_from_player(mvp)
        mvp_pm, mvp_pm_cls = _fmt_pm(mvp.get("plus_minus", 0))
        res_label = "Victoria" if mvp.get("won") else "Derrota"

        runner_line = ""
        if runner:
            r_fg = _fmt_pct(_fg_pct_from_player(runner))
            r_pm, r_pm_cls = _fmt_pm(runner.get("plus_minus", 0))
            runner_line = (
                f'<p class="runner-up"><strong>Se quedó cerca:</strong> '
                f'{_esc(runner["name"])} ({_esc(runner["team"])}) — '
                f'{runner["pts"]} pts · {runner["reb"]} reb · {runner["ast"]} ast · '
                f'{r_fg} TC · 3P {_esc(runner.get("tp", "0/0"))} · '
                f'<span class="{r_pm_cls}">{r_pm}</span></p>'
            )

        mvp_section = f'''
        <section class="block">
          <div class="section-kicker">MVP de la jornada · Solo ganadores</div>
          <div class="mvp-card">
            {mvp_visual}
            <div class="mvp-body">
              <div class="mvp-meta">{_esc(mvp["team"])} · {res_label} {_esc(mvp["score_line"])} vs {_esc(mvp["opp"])} · {_esc(mvp["minutes"])} min</div>
              <h2 class="mvp-name">{_esc(mvp["name"])}</h2>
              <div class="stat-strip">
                <div><strong>{mvp["pts"]}</strong><span>PTS</span></div>
                <div><strong>{mvp["reb"]}</strong><span>REB</span></div>
                <div><strong>{mvp["ast"]}</strong><span>AST</span></div>
                <div><strong>{_fmt_pct(mvp_fg_pct)}</strong><span>% TC</span></div>
                <div><strong>{_esc(mvp.get("tp", "0/0"))}</strong><span>3P</span></div>
                <div class="{mvp_pm_cls}"><strong>{mvp_pm}</strong><span>+/−</span></div>
              </div>
              <div class="mvp-extra">
                <span>TC {_esc(mvp.get("fg", "0/0"))}</span>
                <span>TL {_esc(mvp.get("ft", "0/0"))}</span>
                <span>ROB {mvp.get("stl", 0)}</span>
                <span>TAP {mvp.get("blk", 0)}</span>
                <span>PÉR {mvp.get("tov", 0)}</span>
              </div>
              {runner_line}
            </div>
          </div>
        </section>'''

    court_html = _render_court(quinteto, mvp["person_id"] if mvp else None, credits, out_dir)
    signals_html = _render_signals(signals, credits, out_dir)
    games_html = "\n".join(_render_game_card(g, credits, out_dir) for g in games)
    spanish_section = _render_spanish_section(edition.get("spanish"), credits, out_dir)

    # Agenda cuadrada
    up_cols = "cols-3" if (len(upcoming) >= 5 and len(upcoming) != 4) else "cols-2"
    if len(upcoming) == 1:
        up_cols = "cols-1"
    upcoming_cards = []
    for u in upcoming:
        ar = records_map.get(u["away"], "")
        hr = records_map.get(u["home"], "")
        a_rec = f'<span class="cal-rec">({ar})</span>' if ar else ""
        h_rec = f'<span class="cal-rec">({hr})</span>' if hr else ""
        upcoming_cards.append(
            f'<div class="cal-cell">'
            f'  <div class="cal-time">{_esc(u["date_es"])} · {_esc(u["tipoff_cet"])}</div>'
            f'  <div class="cal-match">'
            f'    <div class="cal-team"><strong>{_esc(u["away"])}</strong>{a_rec}</div>'
            f'    <span class="cal-at">@</span>'
            f'    <div class="cal-team"><strong>{_esc(u["home"])}</strong>{h_rec}</div>'
            f'  </div>'
            f'</div>'
        )
    upcoming_html = (
        f'<div class="cal-grid {up_cols}">{"".join(upcoming_cards)}</div>'
        if upcoming_cards
        else '<p class="footnote">Sin partidos programados para la próxima madrugada.</p>'
    )

    warn_banner = ""
    if incomplete > 0:
        warn_banner = f'<div class="warn-box">Aviso de verificación: {incomplete} partido(s) de la fecha todavía no estaban en estado FINAL al generar este borrador.</div>'

    if PHOTO_MODE == "nba_headshot":
        photo_note = "Retratos uniformes obtenidos de los perfiles oficiales de la NBA (uso interno de prototipo)."
    elif PHOTO_MODE == "wikimedia":
        photo_note = "Retratos fijos por jugador y equipo (con respaldo Wikimedia Commons CC/PD si falta recorte)."
    else:
        photo_note = "Tarjetas tipográficas de dorsal."

    p = PALETTE
    html_doc = f'''<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{_esc(BRAND_NAME)} · NBA · {_esc(edition["slate_date"])}</title>
  <style>
    :root {{
      --paper: {p["paper"]};
      --surface: {p["surface"]};
      --card: {p["card"]};
      --court: {p["court"]};
      --paint: {p["paint"]};
      --ink: {p["ink"]};
      --muted: {p["muted"]};
      --rule: {p["rule"]};
      --accent: {p["accent"]};
      --pos: {p["positive"]};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      line-height: 1.45;
      padding: 20px 14px 48px;
    }}
    a {{ color: inherit; text-decoration: none; border-bottom: 1px dotted var(--rule); }}
    a:hover {{ color: var(--accent); border-bottom-color: var(--accent); }}
    .sheet {{ max-width: 880px; margin: 0 auto; }}
    .masthead {{
      border-top: 3px solid var(--ink);
      border-bottom: 1px solid var(--ink);
      padding: 16px 0 12px;
      text-align: center;
    }}
    .masthead-kicker {{
      font-size: 0.72rem;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: var(--muted);
    }}
    .masthead h1 {{
      margin: 4px 0 2px;
      font-family: Georgia, "Times New Roman", serif;
      font-size: clamp(2.1rem, 6vw, 3.2rem);
      font-weight: 700;
      letter-spacing: 0.04em;
    }}
    .masthead-sub {{
      font-family: Georgia, "Times New Roman", serif;
      font-style: italic;
      font-size: 0.92rem;
      color: var(--muted);
    }}
    .meta-bar {{
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 6px;
      border-bottom: 1px solid var(--rule);
      padding: 8px 0;
      font-size: 0.76rem;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.05em;
    }}
    .warn-box {{
      margin-top: 14px;
      border: 1px solid var(--accent);
      background: rgba(158, 42, 43, 0.07);
      color: var(--accent);
      padding: 10px 12px;
      font-size: 0.85rem;
      font-weight: 600;
    }}
    .block {{
      margin-top: 26px;
      padding-bottom: 24px;
      border-bottom: 1px solid var(--rule);
    }}
    .section-kicker {{
      font-size: 0.74rem;
      font-weight: 700;
      letter-spacing: 0.12em;
      text-transform: uppercase;
      color: var(--accent);
      margin-bottom: 12px;
    }}
    .pm-pos {{ color: var(--pos); font-weight: 700; }}
    .pm-neg {{ color: var(--accent); font-weight: 700; }}
    .pm-zero {{ color: var(--muted); font-weight: 600; }}

    /* === MVP === */
    .mvp-card {{
      display: grid;
      grid-template-columns: 200px 1fr;
      gap: 20px;
      background: var(--card);
      border: 1px solid var(--rule);
      padding: 16px;
      align-items: center;
    }}
    .mvp-photo {{ margin: 0; }}
    .mvp-photo-frame {{
      width: 100%;
      height: 196px;
      background: linear-gradient(180deg, #EFE9DC 0%, #E5DCC9 100%);
      border: 1px solid var(--rule);
      border-bottom: 3px solid var(--accent);
      display: flex;
      align-items: flex-end;
      justify-content: center;
      overflow: hidden;
    }}
    .mvp-photo-frame img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      object-position: center bottom;
      display: block;
    }}
    .mvp-photo figcaption {{
      font-size: 0.62rem;
      color: var(--muted);
      margin-top: 4px;
      line-height: 1.25;
    }}
    .mvp-dorsal {{
      background: var(--ink);
      color: var(--paper);
      height: 196px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      border-bottom: 4px solid var(--accent);
    }}
    .dorsal-team {{ font-size: 0.78rem; letter-spacing: 0.16em; opacity: 0.75; }}
    .dorsal-num {{ font-family: Georgia, "Times New Roman", serif; font-size: 3.1rem; font-weight: 700; line-height: 1.05; }}
    .mvp-meta {{
      font-size: 0.76rem;
      text-transform: uppercase;
      letter-spacing: 0.05em;
      color: var(--muted);
    }}
    .mvp-name {{
      margin: 4px 0 12px;
      font-family: Georgia, "Times New Roman", serif;
      font-size: 1.9rem;
      line-height: 1.1;
    }}
    .stat-strip {{
      display: grid;
      grid-template-columns: repeat(6, minmax(0, 1fr));
      gap: 6px;
      border-top: 1px solid var(--rule);
      border-bottom: 1px solid var(--rule);
      padding: 10px 0;
      font-variant-numeric: tabular-nums;
    }}
    .stat-strip div {{ text-align: center; }}
    .stat-strip strong {{
      display: block;
      font-size: 1.12rem;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .stat-strip span {{
      font-size: 0.65rem;
      color: var(--muted);
      letter-spacing: 0.08em;
    }}
    .mvp-extra {{
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
      margin-top: 9px;
      font-size: 0.76rem;
      color: var(--muted);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .runner-up {{
      margin: 10px 0 0;
      padding-top: 8px;
      border-top: 1px dashed var(--rule);
      font-size: 0.82rem;
      color: var(--muted);
    }}

    /* === Media pista Quinteto Ideal === */
    .court-wrap {{
      position: relative;
      width: 100%;
      aspect-ratio: 400 / 315;
      border: 1px solid var(--rule);
      background: var(--court);
      overflow: hidden;
    }}
    .court-svg {{
      position: absolute;
      inset: 0;
      width: 100%;
      height: 100%;
      display: block;
    }}
    .court-node {{
      position: absolute;
      transform: translate(-50%, -50%);
      width: 152px;
      background: rgba(251, 249, 244, 0.96);
      border: 1px solid var(--rule);
      border-top: 3px solid var(--ink);
      padding: 6px 6px 7px;
      text-align: center;
      box-shadow: 0 4px 14px rgba(26, 25, 23, 0.09);
      z-index: 2;
    }}
    .court-node.is-mvp {{
      border-color: var(--accent);
      border-top-width: 3px;
      box-shadow: 0 6px 18px rgba(158, 42, 43, 0.22);
    }}
    .c-mvp-badge {{
      position: absolute;
      top: -9px;
      right: 6px;
      background: var(--accent);
      color: var(--paper);
      font-size: 0.56rem;
      font-weight: 800;
      letter-spacing: 0.08em;
      padding: 1px 5px;
    }}
    .pos-c  {{ left: 50%; top: 20%; }}
    .pos-f1 {{ left: 17%; top: 48%; }}
    .pos-f2 {{ left: 83%; top: 48%; }}
    .pos-g1 {{ left: 31%; top: 79%; }}
    .pos-g2 {{ left: 69%; top: 79%; }}
    .c-avatar {{
      width: 62px;
      height: 62px;
      margin: 0 auto 4px;
      border-radius: 50%;
      background: #E8E0CF;
      border: 2px solid var(--ink);
      overflow: hidden;
      display: flex;
      align-items: flex-end;
      justify-content: center;
    }}
    .court-node.is-mvp .c-avatar {{ border-color: var(--accent); }}
    .c-avatar img {{ width: 100%; height: 100%; object-fit: cover; object-position: center top; display: block; }}
    .c-avatar.is-dorsal {{
      background: var(--ink);
      color: var(--paper);
      align-items: center;
      font-family: Georgia, "Times New Roman", serif;
      font-weight: 700;
      font-size: 1.05rem;
    }}
    .c-pill {{
      font-size: 0.62rem;
      font-weight: 800;
      letter-spacing: 0.08em;
      color: var(--accent);
      text-transform: uppercase;
    }}
    .c-name {{
      font-family: Georgia, "Times New Roman", serif;
      font-weight: 700;
      font-size: 0.85rem;
      line-height: 1.15;
      margin: 1px 0 2px;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .c-stat {{
      font-size: 0.72rem;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .c-sub {{
      font-size: 0.63rem;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}

    /* === Señales visuales === */
    .signals-grid {{
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 10px;
    }}
    .sig-card {{
      background: var(--card);
      border: 1px solid var(--rule);
      border-top: 3px solid var(--ink);
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .sig-top {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 8px;
    }}
    .sig-tag {{
      font-size: 0.63rem;
      font-weight: 800;
      text-transform: uppercase;
      letter-spacing: 0.09em;
      color: var(--accent);
    }}
    .sig-hero {{
      display: flex;
      align-items: baseline;
      flex-wrap: wrap;
      gap: 2px 6px;
      margin-top: 2px;
    }}
    .sig-hero strong {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 1.65rem;
      line-height: 1;
      font-variant-numeric: tabular-nums;
    }}
    .sig-hero span {{
      font-size: 0.65rem;
      color: var(--muted);
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .sig-avatar {{
      width: 48px;
      height: 48px;
      flex: 0 0 48px;
      border-radius: 50%;
      border: 1.5px solid var(--rule);
      background: #E8E0CF;
      overflow: hidden;
      display: flex;
      align-items: flex-end;
      justify-content: center;
    }}
    .sig-avatar img {{ width: 100%; height: 100%; object-fit: cover; object-position: center top; display: block; }}
    .sig-avatar.is-dorsal {{
      background: var(--ink);
      color: var(--paper);
      align-items: center;
      font-family: Georgia, "Times New Roman", serif;
      font-size: 0.9rem;
      font-weight: 700;
    }}
    .sig-title {{
      font-weight: 700;
      font-size: 0.88rem;
      line-height: 1.2;
    }}
    .sig-sub {{
      font-size: 0.74rem;
      color: var(--muted);
      line-height: 1.3;
    }}
    .sig-meter {{
      margin-top: auto;
      height: 7px;
      background: var(--surface);
      border: 1px solid var(--rule);
      overflow: hidden;
    }}
    .sig-meter-fill {{
      height: 100%;
      background: var(--accent);
    }}
    .sig-bars {{
      margin-top: auto;
      display: flex;
      flex-direction: column;
      gap: 4px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.7rem;
    }}
    .sig-bar-row {{
      display: grid;
      grid-template-columns: 32px 1fr 40px;
      align-items: center;
      gap: 6px;
    }}
    .sb-lbl {{ font-weight: 700; color: var(--muted); }}
    .sb-track {{ height: 7px; background: var(--surface); border: 1px solid var(--rule); overflow: hidden; }}
    .sb-fill {{ height: 100%; }}
    .bar-win {{ background: var(--ink); }}
    .bar-lose {{ background: #B8AD97; }}
    .sb-val {{ text-align: right; font-variant-numeric: tabular-nums; font-weight: 700; }}

    /* === Marcadores 2 vs 2 === */
    .games-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 12px;
    }}
    .game-card {{
      background: var(--card);
      border: 1px solid var(--rule);
      overflow: hidden;
    }}
    .game-head {{
      display: grid;
      grid-template-columns: 1fr auto 1fr;
      align-items: center;
      gap: 8px;
      background: var(--surface);
      border-bottom: 1px solid var(--rule);
      padding: 8px 12px;
      font-variant-numeric: tabular-nums;
    }}
    .gh-team {{
      display: flex;
      align-items: baseline;
      gap: 6px;
    }}
    .gh-home {{ justify-content: flex-end; }}
    .gh-code {{ font-size: 0.86rem; font-weight: 800; letter-spacing: 0.04em; }}
    .gh-score {{ font-family: Georgia, "Times New Roman", serif; font-size: 1.25rem; font-weight: 700; }}
    .gh-team.loser {{ color: var(--muted); }}
    .gh-final {{
      font-size: 0.62rem;
      letter-spacing: 0.1em;
      color: var(--muted);
      border: 1px solid var(--rule);
      padding: 1px 5px;
      background: var(--card);
    }}
    .game-duels {{ padding: 4px 10px 8px; }}
    .duel-row {{
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
      align-items: center;
      gap: 6px;
      padding: 7px 0;
      border-bottom: 1px dashed var(--rule);
    }}
    .duel-row:last-child {{ border-bottom: none; }}
    .duel-p {{
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
    }}
    .duel-right {{ justify-content: flex-end; text-align: right; }}
    .duel-info {{ min-width: 0; }}
    .duel-name {{
      font-weight: 700;
      font-size: 0.77rem;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .duel-main {{
      font-size: 0.71rem;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-variant-numeric: tabular-nums;
      font-weight: 700;
    }}
    .duel-meta {{
      font-size: 0.61rem;
      color: var(--muted);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .duel-vs {{
      font-size: 0.56rem;
      font-weight: 800;
      color: var(--muted);
      letter-spacing: 0.06em;
    }}
    .m-avatar {{
      width: 36px;
      height: 36px;
      flex: 0 0 36px;
      border-radius: 50%;
      background: #E8E0CF;
      border: 1px solid var(--rule);
      overflow: hidden;
      display: flex;
      align-items: flex-end;
      justify-content: center;
    }}
    .m-avatar img {{ width: 100%; height: 100%; object-fit: cover; object-position: center top; display: block; }}
    .m-avatar.is-dorsal {{
      background: var(--ink);
      color: var(--paper);
      align-items: center;
      font-family: Georgia, "Times New Roman", serif;
      font-size: 0.72rem;
      font-weight: 700;
    }}

    /* === Clasificación con flechas === */
    .two-col {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.79rem;
      background: var(--card);
      border: 1px solid var(--rule);
    }}
    th, td {{
      padding: 6px 6px;
      border-bottom: 1px solid var(--rule);
      text-align: left;
    }}
    th {{
      font-size: 0.65rem;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: var(--muted);
      background: var(--surface);
    }}
    td.num, th.num {{
      text-align: right;
      font-variant-numeric: tabular-nums;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      white-space: nowrap;
    }}
    .rank-num {{ width: 24px; }}
    .trend-cell {{ width: 32px; text-align: center !important; padding: 6px 2px; }}
    .trend {{
      font-size: 0.66rem;
      font-weight: 800;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      white-space: nowrap;
    }}
    .trend-up {{ color: var(--pos); }}
    .trend-down {{ color: var(--accent); }}
    .trend-flat {{ color: var(--muted); opacity: 0.65; }}
    tr.zone-playin td {{ border-top: 2px dashed var(--accent); }}
    .tag-pi {{
      font-size: 0.58rem;
      color: var(--accent);
      border: 1px solid var(--accent);
      padding: 0 3px;
      margin-left: 3px;
      vertical-align: middle;
    }}
    .conf-title {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 1rem;
      margin: 0 0 6px;
    }}

    /* === Agenda cuadrada === */
    .cal-grid {{
      display: grid;
      border-top: 1px solid var(--rule);
      border-left: 1px solid var(--rule);
      background: var(--card);
    }}
    .cal-grid.cols-3 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
    .cal-grid.cols-2 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    .cal-grid.cols-1 {{ grid-template-columns: 1fr; }}
    .cal-cell {{
      border-right: 1px solid var(--rule);
      border-bottom: 1px solid var(--rule);
      padding: 12px 10px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 6px;
      text-align: center;
      min-height: 76px;
    }}
    .cal-time {{
      font-size: 0.67rem;
      font-weight: 700;
      letter-spacing: 0.06em;
      color: var(--accent);
      background: var(--surface);
      border: 1px solid var(--rule);
      padding: 2px 7px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      white-space: nowrap;
    }}
    .cal-match {{
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 8px;
      font-size: 0.92rem;
    }}
    .cal-team {{
      display: flex;
      flex-direction: column;
      align-items: center;
      line-height: 1.15;
    }}
    .cal-rec {{
      font-size: 0.64rem;
      color: var(--muted);
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    }}
    .cal-at {{ font-size: 0.72rem; color: var(--muted); font-weight: 700; }}

    .footnote {{
      margin-top: 18px;
      font-size: 0.74rem;
      color: var(--muted);
      line-height: 1.5;
    }}

    @media (max-width: 780px) {{
      .signals-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .games-grid, .two-col {{ grid-template-columns: 1fr; }}
      .cal-grid.cols-3 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    @media (max-width: 620px) {{
      .mvp-card {{ grid-template-columns: 1fr; }}
      .mvp-photo-frame, .mvp-dorsal {{ height: 185px; }}
      .stat-strip {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .court-wrap {{ aspect-ratio: 3 / 3.9; min-height: 440px; }}
      .court-node {{ width: 112px; padding: 5px 4px 6px; }}
      .pos-c  {{ left: 50%; top: 17%; }}
      .pos-f1 {{ left: 20%; top: 47%; }}
      .pos-f2 {{ left: 80%; top: 47%; }}
      .pos-g1 {{ left: 25%; top: 80%; }}
      .pos-g2 {{ left: 75%; top: 80%; }}
      .c-avatar {{ width: 46px; height: 46px; }}
      .c-name {{ font-size: 0.72rem; }}
      .c-stat {{ font-size: 0.64rem; }}
      .c-sub {{ font-size: 0.56rem; }}
      .signals-grid {{ grid-template-columns: 1fr; }}
      .cal-grid.cols-3, .cal-grid.cols-2 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .m-avatar {{ display: none; }}
    }}
    .has-photo.is-cutout {{ background: var(--surface); }}
    .has-photo.is-cutout img {{ width: 100%; height: 100%; object-fit: contain; object-position: center bottom; padding: 4px 4px 0 4px; }}
  </style>
</head>
<body>
  <main class="sheet">
    <header class="masthead">
      <div class="masthead-kicker">Edición NBA · Bloque 1</div>
      <h1>{_esc(BRAND_NAME)}</h1>
      <div class="masthead-sub">{_esc(BRAND_TAGLINE)}</div>
    </header>
    <div class="meta-bar">
      <span>{_esc(_fecha_es_larga(now_es))}</span>
      <span>Jornada NBA: {_esc(edition["slate_date"])} ({len(games)} partidos)</span>
      <span>Generado: {_esc(now_es.strftime("%H:%M %Z"))}</span>
    </div>

    {warn_banner}
    {mvp_section}

    <section class="block">
      <div class="section-kicker">Quinteto ideal de la jornada</div>
      {court_html}
      <p class="footnote" style="margin-top:8px;">Puestos marcados con (*) completados por flexibilidad ante ausencia de posición exacta. Aro carmesí: MVP de la jornada.</p>
    </section>

    <section class="block">
      <div class="section-kicker">Señales frías de la noche</div>
      {signals_html}
    </section>

    <section class="block">
      <div class="section-kicker">Marcadores y duelo 2 vs 2</div>
      <div class="games-grid">
        {games_html}
      </div>
    </section>

    {spanish_section}

    <section class="block">
      <div class="section-kicker">Pulso de la liga (Top 10 · Play-In)</div>
      <div class="two-col">
        <div>
          <h3 class="conf-title">Conferencia Este</h3>
          <table>
            <thead><tr><th class="num">#</th><th class="trend-cell">±</th><th>Equipo</th><th class="num">Bal.</th><th class="num">JD</th><th class="num">Ú10</th><th class="num">Rac.</th></tr></thead>
            <tbody>{_standings_rows(standings.get("east", []))}</tbody>
          </table>
        </div>
        <div>
          <h3 class="conf-title">Conferencia Oeste</h3>
          <table>
            <thead><tr><th class="num">#</th><th class="trend-cell">±</th><th>Equipo</th><th class="num">Bal.</th><th class="num">JD</th><th class="num">Ú10</th><th class="num">Rac.</th></tr></thead>
            <tbody>{_standings_rows(standings.get("west", []))}</tbody>
          </table>
        </div>
      </div>
      <p class="footnote" style="margin-top:8px;">Variación de puesto respecto al cierre de la jornada anterior: <span class="trend-up">▲</span> sube · <span class="trend-down">▼</span> baja · <span class="trend-flat">—</span> se mantiene.</p>
    </section>

    <section class="block">
      <div class="section-kicker">Agenda próxima madrugada (hora España)</div>
      {upcoming_html}
    </section>

    <footer class="footnote">
      <strong>Metodología abierta:</strong> datos extraídos de la CDN oficial de la NBA ({_esc(edition.get("source_mode", "live_cdn"))}).
      La elección de MVP (restringida a ganadores), Quinteto Ideal y líderes por equipo usa una puntuación interna de eficiencia neta sobre box score para evitar sesgos de volumen vacío.
      {_esc(photo_note)}
    </footer>
  </main>
</body>
</html>'''

    out_path = out_dir / "index.html"
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path
