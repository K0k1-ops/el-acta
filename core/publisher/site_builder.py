from __future__ import annotations

import html
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.config import BRAND_NAME, BRAND_TAGLINE, CONTENT_DIR, PALETTE, ROOT, TIMEZONE_ES

DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MESES_ES = [
    "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
    "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
]


def _esc(val) -> str:
    return html.escape(str(val if val is not None else ""))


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


def list_nba_editions(nba_root: Path | None = None) -> list[tuple[str, Path]]:
    base = nba_root or (CONTENT_DIR / "nba")
    if not base.exists():
        return []
    found: list[tuple[str, Path]] = []
    for entry in base.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not DATE_DIR_RE.fullmatch(entry.name):
            continue
        if (entry / "index.html").exists() and (entry / "edition.json").exists():
            found.append((entry.name, entry))
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def _tz_label_from_upcoming(upcoming: list[dict]) -> str:
    if any("CEST" in str(u.get("tipoff_cet", "")) for u in upcoming if isinstance(u, dict)):
        return "CEST"
    if upcoming:
        return "CET"
    return datetime.now(ZoneInfo(TIMEZONE_ES)).strftime("%Z") or "CET"


def _fmt_diff_es(val) -> str:
    if val is None:
        return "—"
    num = float(val)
    sign = "+" if num > 0 else ""
    if num.is_integer():
        return f"{sign}{int(num)}"
    return f"{sign}{num:.1f}".replace(".", ",")


def _qa_ok(qa_path: Path) -> tuple[bool, dict]:
    if not qa_path.exists():
        return False, {}
    try:
        qa = json.loads(qa_path.read_text(encoding="utf-8"))
        return qa.get("all_passed") is True, qa
    except Exception:
        return False, {}


def _render_slot_css() -> str:
    p = PALETTE
    return f"""
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; background: {p["paper"]}; color: {p["ink"]};
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      line-height: 1.5;
    }}
    .wrap {{ max-width: 820px; margin: 0 auto; padding: 28px 18px 48px; }}
    .nav {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 20px; font-size: 0.9rem; }}
    .nav a {{ color: {p["accent"]}; text-decoration: none; font-weight: 600; }}
    .card {{
      background: {p["card"]}; border: 1px solid {p["rule"]};
      border-top: 4px solid {p["accent"]}; padding: 22px;
    }}
    .kicker {{
      font-size: 0.78rem; font-weight: 700; letter-spacing: 0.08em;
      text-transform: uppercase; color: {p["positive"]};
    }}
    h1 {{
      font-family: Georgia, "Times New Roman", serif;
      font-size: 1.9rem; margin: 6px 0 6px; line-height: 1.2;
    }}
    .sub {{ color: {p["muted"]}; margin: 0 0 18px; }}
    .figure {{ margin: 0 0 18px; text-align: center; }}
    .figure img {{
      width: 100%; max-width: 560px; height: auto;
      border: 1px solid {p["rule"]}; background: {p["surface"]};
    }}
    .copy {{
      background: {p["surface"]}; border: 1px solid {p["rule"]};
      padding: 14px 16px; font-size: 0.96rem; margin-bottom: 18px;
    }}
    .copy p {{ margin: 0 0 8px; }}
    .copy p:last-child {{ margin-bottom: 0; }}
    table {{ width: 100%; border-collapse: collapse; margin-top: 12px; font-size: 0.92rem; }}
    th, td {{ padding: 8px 10px; border-bottom: 1px solid {p["rule"]}; text-align: left; }}
    th {{ font-size: 0.78rem; text-transform: uppercase; letter-spacing: 0.05em; color: {p["muted"]}; }}
    .mono {{ font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    .feat-row {{ background: {p["surface"]}; font-weight: 700; }}
    footer {{ margin-top: 22px; font-size: 0.8rem; color: {p["muted"]}; }}
    """


def _render_lupa_page(date_str: str, angle: dict, text: str, has_social: bool, noindex: bool) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    paras = "".join(
        f"<p>{_esc(ln)}</p>" if ln.strip() else ""
        for ln in (text or "").splitlines()
    )
    soc_link = ' · <a href="../social/index.html">Carrusel 4:5</a>' if has_social else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>La lupa · {_esc(angle.get("title", ""))} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../index.html">Briefing completo</a>{soc_link}
    </nav>
    <article class="card">
      <div class="kicker">{_esc(angle.get("kicker", "LA LUPA"))} · Jornada {_esc(_fecha_es(date_str))}</div>
      <h1>{_esc(angle.get("title", "Dato de la jornada"))}</h1>
      <p class="sub">{_esc(angle.get("hero", ""))} {_esc(angle.get("hero_sub", ""))} · {_esc(angle.get("subtitle", ""))}</p>
      <div class="figure">
        <img src="./lupa_card.png" alt="Tarjeta La lupa {_esc(angle.get('title', ''))}" loading="eager" />
      </div>
      <div class="copy">{paras}</div>
    </article>
    <footer>{_esc(BRAND_NAME)} · Datos verificados de box score oficial.</footer>
  </main>
</body>
</html>"""


def _render_previa_page(date_str: str, data: dict, text: str, noindex: bool) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    tz = str(data.get("tz_label") or "CET")
    feat = data.get("featured") or {}
    games = data.get("games") or []
    rows = []
    for g in games:
        cls = ' class="feat-row"' if g.get("game_id") == feat.get("game_id") else ""
        rows.append(
            f"<tr{cls}>"
            f'<td class="mono">{_esc(g.get("tipoff_cet", ""))}</td>'
            f'<td>{_esc(g.get("away", ""))} ({_esc(g.get("away_record", "-"))}) @ {_esc(g.get("home", ""))} ({_esc(g.get("home_record", "-"))})</td>'
            f'<td class="mono">{_esc(_fmt_diff_es(g.get("away_diff")))} / {_esc(_fmt_diff_es(g.get("home_diff")))}</td>'
            f'<td class="mono">{_esc(g.get("away_streak", "-"))} / {_esc(g.get("home_streak", "-"))}</td>'
            f"</tr>"
        )
    paras = "".join(
        f"<p>{_esc(ln)}</p>" if ln.strip() else ""
        for ln in (text or "").splitlines()
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>La previa {tz} · Madrugada {_esc(data.get("display_date_es", date_str))} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../../ultima/index.html">Última edición</a>
    </nav>
    <article class="card">
      <div class="kicker">LA PREVIA {_esc(tz)} · {_esc(data.get("games_count", 0))} PARTIDOS</div>
      <h1>Madrugada del {_esc(data.get("display_date_es", date_str))}</h1>
      <p class="sub">Destacado: {_esc(feat.get("away", ""))} @ {_esc(feat.get("home", ""))} · {_esc(feat.get("tipoff_cet", ""))}</p>
      <div class="figure">
        <img src="./previa_card.png" alt="Tarjeta La previa {_esc(date_str)}" loading="eager" />
      </div>
      <table>
        <thead>
          <tr><th>Hora ({_esc(tz)})</th><th>Partido (balance)</th><th>Dif.</th><th>Racha</th></tr>
        </thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
      <div class="copy" style="margin-top:18px;">{paras}</div>
    </article>
    <footer>{_esc(BRAND_NAME)} · Horarios convertidos a {_esc(TIMEZONE_ES)} ({_esc(tz)}).</footer>
  </main>
</body>
</html>"""


def _copy_lupa(src: Path, dst: Path, date_str: str, noindex: bool) -> dict | None:
    lupa_src = src / "lupa"
    if not lupa_src.is_dir():
        return None
    ok, _ = _qa_ok(lupa_src / "qa_report.json")
    j_path = lupa_src / "lupa.json"
    t_path = lupa_src / "lupa.txt"
    c_path = lupa_src / "lupa_card.png"
    if not (ok and j_path.exists() and t_path.exists() and c_path.exists()):
        return None
    angle = json.loads(j_path.read_text(encoding="utf-8"))
    text = t_path.read_text(encoding="utf-8").strip()
    lupa_dst = dst / "lupa"
    lupa_dst.mkdir(parents=True, exist_ok=True)
    for fp in (j_path, t_path, c_path):
        shutil.copy2(fp, lupa_dst / fp.name)
    v_path = lupa_src / "lupa_9x16.mp4"
    if v_path.exists():
        shutil.copy2(v_path, lupa_dst / v_path.name)
    c_dir = lupa_src / "carousel"
    if c_dir.is_dir():
        shutil.copytree(c_dir, lupa_dst / "carousel", dirs_exist_ok=True)
    has_social = (src / "social" / "index.html").exists()
    (lupa_dst / "index.html").write_text(
        _render_lupa_page(date_str, angle, text, has_social=has_social, noindex=noindex),
        encoding="utf-8",
    )
    return {
        "date": date_str,
        "kicker": angle.get("kicker", "LA LUPA"),
        "title": angle.get("title", ""),
        "hero": angle.get("hero", ""),
        "hero_sub": angle.get("hero_sub", ""),
        "subtitle": angle.get("subtitle", ""),
    }



def _render_historico_page(date_str: str, data: dict, slide_names: list[str], has_social: bool, noindex: bool) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    label = str(data.get("label") or "ANOMALÍA")
    title = str(data.get("title") or "Registro destacado")
    hero = str(data.get("hero") or "")
    hero_sub = str(data.get("hero_sub") or "")
    headline = str(data.get("headline") or "")
    note = str(data.get("note") or "")
    sub = " · ".join(p for p in (hero, hero_sub) if p)
    soc_link = ' · <a href="../social/index.html">Carrusel 4:5</a>' if has_social else ""
    slides_html = "".join(
        f'<div class="figure"><img src="./carousel/{_esc(name)}" alt="{_esc(label)} {_esc(title)} · lámina {i}" loading="eager" /></div>'
        for i, name in enumerate(slide_names, 1)
    )
    copy_paras = "".join(f"<p>{_esc(p)}</p>" for p in (headline, note) if p.strip())
    rows = "".join(
        f'<tr><td>{_esc(m.get("label", ""))}</td><td class="mono">{_esc(m.get("value", "—"))}</td></tr>'
        for m in (data.get("metrics") or [])
        if isinstance(m, dict)
    )
    metrics_table = f"<table><tbody>{rows}</tbody></table>" if rows else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>{_esc(label)} · {_esc(title)} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../index.html">Briefing completo</a>{soc_link}
    </nav>
    <article class="card">
      <div class="kicker">{_esc(label)} · Jornada {_esc(_fecha_es(date_str))}</div>
      <h1>{_esc(title)}</h1>
      <p class="sub">{_esc(sub)}</p>
      {slides_html}
      <div class="copy">{copy_paras}</div>
      {metrics_table}
    </article>
    <footer>{_esc(BRAND_NAME)} · Datos verificados de box score oficial.</footer>
  </main>
</body>
</html>"""


def _copy_historico(src: Path, dst: Path, date_str: str, noindex: bool) -> dict | None:
    h_src = src / "historico"
    j_path = h_src / "historico.json"
    c_dir = h_src / "carousel"
    if not (j_path.is_file() and c_dir.is_dir()):
        return None
    try:
        data = json.loads(j_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if data.get("triggered") is not True:
        return None
    slide_names = sorted(p.name for p in c_dir.glob("slide_*.jpg"))
    if not slide_names:
        return None
    h_dst = dst / "historico"
    h_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(j_path, h_dst / "historico.json")
    t_path = h_src / "historico.txt"
    if t_path.is_file():
        shutil.copy2(t_path, h_dst / "historico.txt")
    shutil.copytree(c_dir, h_dst / "carousel", dirs_exist_ok=True)
    has_social = (src / "social" / "index.html").exists()
    (h_dst / "index.html").write_text(
        _render_historico_page(date_str, data, slide_names, has_social=has_social, noindex=noindex),
        encoding="utf-8",
    )
    return {"date": date_str, "label": data.get("label", "ANOMALÍA"), "title": data.get("title", "")}





OFICIAL_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:-\d{2})?$")



def _list_nba_parte(nba_root: Path | None = None) -> list[tuple[str, Path, dict]]:
    base = (nba_root or (CONTENT_DIR / "nba")) / "_parte"
    if not base.is_dir():
        return []
    out: list[tuple[str, Path, dict]] = []
    for entry in sorted(base.iterdir(), reverse=True):
        jp = entry / "parte.json"
        if entry.is_dir() and jp.is_file():
            out.append((entry.name, entry, json.loads(jp.read_text(encoding="utf-8"))))
    return out

def _render_parte_page(p_date: str, data: dict, slide_names: list[str], noindex: bool = False) -> str:
    import html as _h
    meta_rob = '<meta name="robots" content="noindex,nofollow">' if noindex else ""
    cards = []
    for g in data.get("games") or []:
        rows = []
        for p in (g.get("away_injuries") or []) + (g.get("home_injuries") or []):
            rows.append(f"<li><strong>{_h.escape(str(p.get('team','')))} · {_h.escape(str(p.get('name','')))}</strong> — <span>{_h.escape(str(p.get('status_es','')))}</span> ({_h.escape(str(p.get('reason_es','')))})</li>")
        ret = ""
        if g.get("returned"):
            rn = ", ".join(_h.escape(f"{r['name']} ({r['team']})") for r in g["returned"])
            ret = f'<p class="ret">Salen del parte: {rn}</p>'
        ul = f"<ul>{''.join(rows)}</ul>" if rows else "<p>Sin jugadores en parte.</p>"
        cards.append(f'<section class="card"><h2>{_h.escape(str(g.get("matchup","")))} <small>{_h.escape(str(g.get("tipoff_es","")))}</small></h2>{ul}{ret}</section>')
    imgs = "".join(f'<img src="./carousel/{_h.escape(n)}" alt="Parte médico {p_date}">' for n in slide_names)
    return f"""<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{meta_rob}
<title>El Acta · Parte médico {_h.escape(p_date)}</title>
<style>body{{font-family:system-ui,sans-serif;background:#F6F2E9;color:#181615;max-width:960px;margin:0 auto;padding:24px;line-height:1.5}}
h1{{margin:0 0 6px}}.sub{{color:#6B655D;margin:0 0 20px}}.card{{background:#FBF8F2;border:1px solid #D8D0C2;border-radius:14px;padding:16px;margin:14px 0}}
h2{{margin:0 0 10px;font-size:20px}}h2 small{{color:#B33A22;font-size:14px;margin-left:8px}}ul{{margin:0;padding-left:18px}}
.ret{{color:#2F5D4B;font-weight:600;margin:10px 0 0}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:12px;margin:20px 0}}
img{{width:100%;border-radius:10px;border:1px solid #D8D0C2}}footer{{color:#6B655D;font-size:13px;margin-top:24px;border-top:1px solid #D8D0C2;padding-top:12px}}</style>
</head><body><h1>{_h.escape(str(data.get("headline","Parte médico NBA")))}</h1>
<p class="sub">{_h.escape(str(data.get("display_date_es",p_date)))} · {_h.escape(str(data.get("note","")))}</p>
<div class="grid">{imgs}</div>{"".join(cards)}
<footer>El Acta · Fuente: {_h.escape(str(data.get("source_name","ESPN NBA Injuries")))}. Sin rumores ni plazos no oficiales.</footer></body></html>"""

def _list_nba_oficial(nba_root: Path | None = None) -> list[tuple[str, Path, dict]]:
    base = (nba_root or (CONTENT_DIR / "nba")) / "_oficial"
    if not base.is_dir():
        return []
    found: list[tuple[str, Path, dict]] = []
    for entry in base.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not OFICIAL_DIR_RE.fullmatch(entry.name):
            continue
        ok, _ = _qa_ok(entry / "qa_report.json")
        j_path = entry / "oficial.json"
        if ok and j_path.is_file():
            try:
                data = json.loads(j_path.read_text(encoding="utf-8"))
                if data.get("triggered") is True and (data.get("events") or []):
                    found.append((entry.name, entry, data))
            except Exception:
                continue
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def _render_oficial_page(
    bundle_id: str, data: dict, slide_names: list[str], noindex: bool
) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    dlabel = str(data.get("display_date_es") or bundle_id[:10])
    slides_html = "".join(
        f'<div class="figure"><img src="./carousel/{_esc(name)}" alt="Oficial NBA {_esc(dlabel)} · lámina {i}" loading="eager" /></div>'
        for i, name in enumerate(slide_names, 1)
    )
    rows_html = "".join(
        f"<tr><td><strong>{_esc(ev.get('badge_es', 'OFICIAL'))}</strong></td>"
        f"<td>{_esc(', '.join(ev.get('teams_involved') or [ev.get('team', '')]))}</td>"
        f"<td>{_esc(ev.get('summary_es', ''))}<div style='color:#6B655D;font-size:12px;margin-top:4px;'>{_esc(ev.get('raw_description', ''))}</div></td>"
        f"<td class='mono' style='font-size:11px;'>{_esc(str(ev.get('raw_sha256', ''))[:10])}</td></tr>"
        for ev in (data.get("events") or [])
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>Traspasos / Oficial · {_esc(dlabel)} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../../ultima/index.html">Última edición</a>
    </nav>
    <article class="card">
      <div class="kicker">TRASPASOS / OFICIAL · {_esc(data.get("source_name", "ESPN NBA Transactions"))}</div>
      <h1>{_esc(data.get("headline", "Movimientos oficiales"))}</h1>
      <p class="sub">{_esc(dlabel)} · Sin rumores ni movimientos de G League</p>
      <div class="copy"><p>{_esc(data.get("note", ""))}</p></div>
      {slides_html}
      <h3>Registro verificado</h3>
      <table>
        <thead><tr><th>Tipo</th><th>Equipo(s)</th><th>Movimiento</th><th>SHA</th></tr></thead>
        <tbody>{rows_html}</tbody>
      </table>
    </article>
    <footer>{_esc(BRAND_NAME)} · Fuente: {_esc(data.get("source_name", "ESPN NBA Transactions"))}. Solo operaciones confirmadas.</footer>
  </main>
</body>
</html>"""


def _list_nba_mapa(nba_root: Path | None = None) -> list[tuple[str, Path, dict]]:
    base = (nba_root or (CONTENT_DIR / "nba")) / "_mapa"
    if not base.is_dir():
        return []
    found: list[tuple[str, Path, dict]] = []
    for entry in base.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not DATE_DIR_RE.fullmatch(entry.name):
            continue
        ok, _ = _qa_ok(entry / "qa_report.json")
        j_path = entry / "mapa.json"
        t_path = entry / "mapa.txt"
        if ok and j_path.is_file() and t_path.is_file():
            try:
                data = json.loads(j_path.read_text(encoding="utf-8"))
                found.append((entry.name, entry, data))
            except Exception:
                continue
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def _render_mapa_page(
    target_date: str, data: dict, slide_names: list[str], has_video: bool, noindex: bool
) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    dlabel = str(data.get("display_date_es") or target_date)
    slides_html = "".join(
        f'<div class="figure"><img src="./carousel/{_esc(name)}" alt="El Mapa NBA {_esc(dlabel)} · lámina {i}" loading="eager" /></div>'
        for i, name in enumerate(slide_names, 1)
    )
    video_html = (
        '<div class="figure"><video controls playsinline preload="metadata" src="./mapa_9x16.mp4" '
        'style="width:100%;max-width:360px;border:1px solid #D8D0C2;background:#181615;"></video></div>'
        if has_video else ""
    )

    def _f1(v, signed=False):
        try:
            n = float(v)
        except Exception:
            return "—"
        s = f"{abs(n):.1f}".replace(".", ",")
        if n < 0 and float(f"{abs(n):.1f}") > 0:
            return f"−{s}"
        if signed and n > 0 and float(f"{abs(n):.1f}") > 0:
            return f"+{s}"
        return s

    team_rows = "".join(
        f"<tr><td>{_esc(t.get('tricode', ''))} · {_esc(t.get('name', ''))}</td>"
        f"<td>{_esc(t.get('quadrant_label', ''))}</td>"
        f"<td class='mono'>{_esc(t.get('record', ''))}</td>"
        f"<td class='mono'>{_esc(_f1(t.get('pf_pg', 0)))}</td>"
        f"<td class='mono'>{_esc(_f1(t.get('pa_pg', 0)))}</td>"
        f"<td class='mono'>{_esc(_f1(t.get('diff', 0), signed=True))}</td>"
        f"<td class='mono'>{_esc(_f1(t.get('exp_w', 0)))}</td>"
        f"<td class='mono'>{_esc(t.get('l10', ''))} · {_esc(t.get('streak_es', ''))}</td></tr>"
        for t in (data.get("teams") or [])
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>El Mapa NBA · {_esc(dlabel)} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../../ultima/index.html">Última edición</a>
    </nav>
    <article class="card">
      <div class="kicker">EL MAPA NBA · 30 EQUIPOS · MEDIA {_esc(_f1(data.get("avg_ppg", 115)))} PTS/PJ</div>
      <h1>{_esc(dlabel)}</h1>
      <p class="sub">{_esc(data.get("headline", ""))}</p>
      <div class="copy"><p>{_esc(data.get("note", ""))}</p></div>
      {video_html}
      {slides_html}
      <h3>Tabla completa (30 equipos, ordenados por diferencial)</h3>
      <table>
        <thead><tr><th>Equipo</th><th>Cuadrante</th><th>V-D</th><th>ATQ</th><th>DEF</th><th>Dif.</th><th>V esp.</th><th>L10 / Racha</th></tr></thead>
        <tbody>{team_rows}</tbody>
      </table>
    </article>
    <footer>{_esc(BRAND_NAME)} · Datos oficiales de clasificación NBA.</footer>
  </main>
</body>
</html>"""


def _list_nba_weekly(nba_root: Path | None = None) -> list[tuple[str, Path, dict]]:
    base = (nba_root or (CONTENT_DIR / "nba")) / "_weekly"
    if not base.is_dir():
        return []
    found: list[tuple[str, Path, dict]] = []
    for entry in base.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not DATE_DIR_RE.fullmatch(entry.name):
            continue
        ok, _ = _qa_ok(entry / "qa_report.json")
        j_path = entry / "balance.json"
        t_path = entry / "balance.txt"
        if ok and j_path.is_file() and t_path.is_file():
            try:
                data = json.loads(j_path.read_text(encoding="utf-8"))
                found.append((entry.name, entry, data))
            except Exception:
                continue
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def _render_balance_page(
    week_end: str, data: dict, slide_names: list[str], has_video: bool, noindex: bool
) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    rng = str(data.get("display_range_es") or week_end)
    wlabel = str(data.get("window_label") or "")
    slides_html = "".join(
        f'<div class="figure"><img src="./carousel/{_esc(name)}" alt="Balance semanal {_esc(rng)} · lámina {i}" loading="eager" /></div>'
        for i, name in enumerate(slide_names, 1)
    )
    video_html = (
        '<div class="figure"><video controls playsinline preload="metadata" src="./balance_9x16.mp4" '
        'style="width:100%;max-width:360px;border:1px solid #D8D0C2;background:#181615;"></video></div>'
        if has_video else ""
    )
    team_rows = "".join(
        f"<tr><td>{_esc(t.get('tricode', ''))} · {_esc(t.get('name', ''))}</td>"
        f"<td class='mono'>{_esc(t.get('record', ''))}</td>"
        f"<td class='mono'>{_esc(_pm_es(t.get('diff', 0)))}</td></tr>"
        for t in (data.get("top_teams") or [])
    )
    perf_rows = "".join(
        f"<tr><td>{_esc(p.get('name', ''))} ({_esc(p.get('team', ''))})</td>"
        f"<td class='mono'>{_esc(p.get('pts', 0))}/{_esc(p.get('reb', 0))}/{_esc(p.get('ast', 0))}</td>"
        f"<td class='mono'>{_esc(p.get('fg', '—'))}</td>"
        f"<td class='mono'>{_esc(_pm_es(p.get('plus_minus', 0)))}</td></tr>"
        for p in (data.get("top_single_games") or [])
    )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>Balance semanal · {_esc(rng)} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../../../index.html">← Portada y archivo</a> ·
      <a href="../../ultima/index.html">Última edición</a>
    </nav>
    <article class="card">
      <div class="kicker">BALANCE SEMANAL · {_esc(wlabel)} · {_esc(data.get("games_count", 0))} PARTIDOS</div>
      <h1>{_esc(rng)}</h1>
      <p class="sub">{_esc(data.get("headline", ""))}</p>
      <div class="copy"><p>{_esc(data.get("note", ""))}</p></div>
      {video_html}
      {slides_html}
      <h3>Mejores equipos de la ventana</h3>
      <table>
        <thead><tr><th>Equipo</th><th>Balance</th><th>Dif.</th></tr></thead>
        <tbody>{team_rows}</tbody>
      </table>
      <h3>Top 5 actuaciones individuales</h3>
      <table>
        <thead><tr><th>Jugador</th><th>PTS/REB/AST</th><th>TC</th><th>±</th></tr></thead>
        <tbody>{perf_rows}</tbody>
      </table>
    </article>
    <footer>{_esc(BRAND_NAME)} · Datos verificados de box score oficial.</footer>
  </main>
</body>
</html>"""


def _list_nba_previews(nba_root: Path | None = None) -> list[tuple[str, Path, dict]]:
    base = (nba_root or (CONTENT_DIR / "nba")) / "_previews"
    if not base.exists():
        return []
    found: list[tuple[str, Path, dict]] = []
    for entry in base.iterdir():
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not DATE_DIR_RE.fullmatch(entry.name):
            continue
        ok, qa = _qa_ok(entry / "qa_report.json")
        if not ok or qa.get("has_games") is not True:
            continue
        j_path = entry / "previa.json"
        t_path = entry / "previa.txt"
        c_path = entry / "previa_card.png"
        if j_path.exists() and t_path.exists() and c_path.exists():
            data = json.loads(j_path.read_text(encoding="utf-8"))
            found.append((entry.name, entry, data))
    found.sort(key=lambda x: x[0], reverse=True)
    return found


def _render_rss_feed(editions_meta: list[dict], previews_meta: list[dict], base_url: str) -> tuple[str, int]:
    from datetime import timedelta
    from email.utils import format_datetime
    from xml.sax.saxutils import escape as xml_escape

    tz = ZoneInfo(TIMEZONE_ES)
    now_es = datetime.now(tz)
    items: list[tuple[datetime, str]] = []

    for em in editions_meta[:14]:
        d_str = em["date"]
        pub_dt = datetime.strptime(d_str, "%Y-%m-%d").replace(hour=7, minute=45, tzinfo=tz) + timedelta(days=1)
        link = f"{base_url}/nba/{d_str}/index.html"
        mvp = em.get("mvp") or {}
        desc = f"{em['games_count']} partidos analizados."
        if mvp:
            desc += f" MVP: {mvp.get('name', '')} ({mvp.get('team', '')}) · {mvp.get('pts', 0)} PTS / {mvp.get('reb', 0)} REB / {mvp.get('ast', 0)} AST."
        ed_title = f"Edición NBA · {d_str}"
        items.append((
            pub_dt,
            f"    <item>\n"
            f"      <title>{xml_escape(ed_title)}</title>\n"
            f"      <link>{xml_escape(link)}</link>\n"
            f"      <guid isPermaLink=\"true\">{xml_escape(link)}</guid>\n"
            f"      <pubDate>{format_datetime(pub_dt)}</pubDate>\n"
            f"      <description>{xml_escape(desc)}</description>\n"
            f"    </item>",
        ))
        lupa = em.get("lupa")
        if lupa:
            l_dt = datetime.strptime(d_str, "%Y-%m-%d").replace(hour=13, minute=0, tzinfo=tz) + timedelta(days=1)
            l_link = f"{base_url}/nba/{d_str}/lupa/index.html"
            l_desc = f"{lupa.get('hero', '')} {lupa.get('hero_sub', '')} · {lupa.get('subtitle', '')}".strip()
            l_title = f"La lupa · {lupa.get('title', '')} ({d_str})"
            items.append((
                l_dt,
                f"    <item>\n"
                f"      <title>{xml_escape(l_title)}</title>\n"
                f"      <link>{xml_escape(l_link)}</link>\n"
                f"      <guid isPermaLink=\"true\">{xml_escape(l_link)}</guid>\n"
                f"      <pubDate>{format_datetime(l_dt)}</pubDate>\n"
                f"      <description>{xml_escape(l_desc)}</description>\n"
                f"    </item>",
            ))

    for pm in previews_meta[:10]:
        d_str = pm["date"]
        tz_lbl = pm.get("tz_label", "CET")
        p_dt = datetime.strptime(d_str, "%Y-%m-%d").replace(hour=19, minute=0, tzinfo=tz)
        p_link = f"{base_url}/nba/previa/{d_str}/index.html"
        feat = pm.get("featured") or {}
        p_desc = f"{pm.get('games_count', 0)} partidos ({tz_lbl}). Destacado: {feat.get('away', '')} @ {feat.get('home', '')} ({feat.get('tipoff_cet', '')})."
        p_title = f"La previa {tz_lbl} · {pm.get('display_date_es', d_str)}"
        items.append((
            p_dt,
            f"    <item>\n"
            f"      <title>{xml_escape(p_title)}</title>\n"
            f"      <link>{xml_escape(p_link)}</link>\n"
            f"      <guid isPermaLink=\"true\">{xml_escape(p_link)}</guid>\n"
            f"      <pubDate>{format_datetime(p_dt)}</pubDate>\n"
            f"      <description>{xml_escape(p_desc)}</description>\n"
            f"    </item>",
        ))

    items.sort(key=lambda x: x[0], reverse=True)
    body = "\n".join(x[1] for x in items[:30])
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        '  <channel>\n'
        f'    <title>{xml_escape(BRAND_NAME + " · NBA")}</title>\n'
        f'    <link>{xml_escape(base_url + "/")}</link>\n'
        f'    <description>{xml_escape(BRAND_TAGLINE)}</description>\n'
        '    <language>es-ES</language>\n'
        f'    <lastBuildDate>{format_datetime(now_es)}</lastBuildDate>\n'
        f'{body}\n'
        '  </channel>\n'
        '</rss>\n'
    )
    return xml, len(items[:30])


def _copy_edition(src: Path, dst: Path) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for fname in ("index.html", "edition.json"):
        f = src / fname
        if f.exists():
            shutil.copy2(f, dst / fname)
    for sub in ("assets", "social"):
        s = src / sub
        if s.exists() and s.is_dir():
            shutil.copytree(s, dst / sub, symlinks=False)


def _render_home(
    editions_meta: list[dict],
    noindex: bool,
    latest_lupa: dict | None = None,
    latest_previa: dict | None = None,
) -> str:
    p = PALETTE
    now_es = datetime.now(ZoneInfo(TIMEZONE_ES))
    latest = editions_meta[0]
    mvp = latest.get("mvp")
    has_social = latest.get("has_social", False)
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""

    mvp_block = ""
    if mvp:
        mvp_block = (
            f'<div class="hero-mvp">'
            f'  <span class="kicker-sm">MVP ganador</span>'
            f'  <strong>{_esc(mvp["name"])} ({_esc(mvp["team"])})</strong>'
            f'  <span class="mono">{mvp["pts"]} PTS · {mvp["reb"]} REB · {mvp["ast"]} AST · '
            f'{_pct_es(mvp.get("fg_pct", 0))} TC · 3P {_esc(mvp.get("tp", "0/0"))} · {_pm_es(mvp.get("plus_minus", 0))}</span>'
            f'</div>'
        )

    social_btn = (
        '<a class="btn btn-sec" href="./nba/ultima/social/index.html">Ver carrusel 4:5</a>'
        if has_social else ""
    )

    slots_cards = []
    if latest_lupa:
        slots_cards.append(
            f'<div class="slot-card">'
            f'<div class="slot-tag">{_esc(latest_lupa.get("kicker", "LA LUPA"))}</div>'
            f'<h4>{_esc(latest_lupa.get("title", ""))}</h4>'
            f'<p class="slot-meta">{_esc(latest_lupa.get("hero", ""))} {_esc(latest_lupa.get("hero_sub", ""))} · Jornada {_esc(_fecha_es(latest_lupa["date"]))}</p>'
            f'<a href="./nba/{_esc(latest_lupa["date"])}/lupa/index.html">Abrir La lupa →</a>'
            f'</div>'
        )
    if latest_previa:
        feat = latest_previa.get("featured") or {}
        tz_p = latest_previa.get("tz_label", "CET")
        slots_cards.append(
            f'<div class="slot-card">'
            f'<div class="slot-tag">LA PREVIA {_esc(tz_p)} · {_esc(latest_previa.get("games_count", 0))} PARTIDOS</div>'
            f'<h4>{_esc(feat.get("away", ""))} @ {_esc(feat.get("home", ""))}</h4>'
            f'<p class="slot-meta">Madrugada {_esc(latest_previa.get("display_date_es", latest_previa["date"]))} · {_esc(feat.get("tipoff_cet", ""))}</p>'
            f'<a href="./nba/previa/{_esc(latest_previa["date"])}/index.html">Abrir agenda {_esc(tz_p)} →</a>'
            f'</div>'
        )
    slots_section = (
        '<section><h3>En foco</h3><div class="slot-grid">' + "".join(slots_cards) + '</div></section>'
        if slots_cards else ""
    )

    rows = []
    for em in editions_meta:
        m = em.get("mvp")
        mvp_txt = f"{_esc(m['name'])} ({_esc(m['team'])}) · {m['pts']}p/{m['reb']}r/{m['ast']}a" if m else "—"
        soc_link = (
            f'<a href="./nba/{_esc(em["date"])}/social/index.html">4:5</a>'
            if em.get("has_social") else "—"
        )
        lupa_link = (
            f'<a href="./nba/{_esc(em["date"])}/lupa/index.html">Ver</a>'
            if em.get("has_lupa") else "—"
        )
        rows.append(
            f'<tr>'
            f'  <td class="mono"><a href="./nba/{_esc(em["date"])}/index.html"><strong>{_esc(em["date"])}</strong></a></td>'
            f'  <td class="num">{em["games_count"]}</td>'
            f'  <td>{mvp_txt}</td>'
            f'  <td class="num">{soc_link}</td>'
            f'  <td class="num">{lupa_link}</td>'
            f'</tr>'
        )

    return f'''<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>{_esc(BRAND_NAME)} · NBA · Edición diaria</title>
  <style>
    :root {{
      --paper: {p["paper"]};
      --surface: {p["surface"]};
      --card: {p["card"]};
      --ink: {p["ink"]};
      --muted: {p["muted"]};
      --rule: {p["rule"]};
      --accent: {p["accent"]};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; padding: 24px 16px 56px;
      background: var(--paper); color: var(--ink);
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      line-height: 1.45;
    }}
    .wrap {{ max-width: 820px; margin: 0 auto; }}
    header {{
      border-top: 3px solid var(--ink);
      border-bottom: 1px solid var(--ink);
      padding: 18px 0 14px;
      text-align: center;
    }}
    .kicker {{
      font-size: 0.72rem; letter-spacing: 0.14em; text-transform: uppercase; color: var(--muted);
    }}
    h1 {{
      margin: 4px 0 2px; font-family: Georgia, "Times New Roman", serif;
      font-size: clamp(2.2rem, 6vw, 3.2rem); letter-spacing: 0.04em;
    }}
    .tagline {{
      font-family: Georgia, "Times New Roman", serif; font-style: italic;
      color: var(--muted); font-size: 0.95rem;
    }}
    .hero {{
      margin-top: 24px; background: var(--card); border: 1px solid var(--rule);
      border-top: 4px solid var(--accent); padding: 22px;
    }}
    .hero-tag {{
      font-size: 0.72rem; font-weight: 800; letter-spacing: 0.12em;
      text-transform: uppercase; color: var(--accent);
    }}
    .hero h2 {{
      margin: 6px 0 8px; font-family: Georgia, "Times New Roman", serif; font-size: 1.65rem;
    }}
    .hero-sub {{ color: var(--muted); font-size: 0.9rem; margin: 0 0 14px; }}
    .hero-mvp {{
      background: var(--surface); border: 1px solid var(--rule);
      padding: 12px 14px; display: flex; flex-direction: column; gap: 3px;
      margin-bottom: 16px;
    }}
    .kicker-sm {{
      font-size: 0.66rem; text-transform: uppercase; letter-spacing: 0.1em;
      color: var(--accent); font-weight: 700;
    }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.82rem; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 10px; }}
    .btn {{
      display: inline-block; padding: 10px 18px; font-size: 0.84rem; font-weight: 700;
      text-decoration: none; border: 1px solid var(--ink);
      background: var(--ink); color: var(--paper); letter-spacing: 0.03em;
    }}
    .btn:hover {{ background: var(--accent); border-color: var(--accent); }}
    .btn-sec {{ background: var(--card); color: var(--ink); }}
    .btn-sec:hover {{ background: var(--surface); color: var(--ink); border-color: var(--ink); }}
    section {{ margin-top: 28px; }}
    h3 {{
      font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.12em;
      color: var(--accent); margin: 0 0 10px;
    }}
    table {{
      width: 100%; border-collapse: collapse; background: var(--card);
      border: 1px solid var(--rule); font-size: 0.84rem;
    }}
    th, td {{ padding: 9px 10px; border-bottom: 1px solid var(--rule); text-align: left; }}
    th {{
      background: var(--surface); font-size: 0.68rem; text-transform: uppercase;
      letter-spacing: 0.07em; color: var(--muted);
    }}
    td.num, th.num {{ text-align: right; font-variant-numeric: tabular-nums; }}
    table a {{ color: var(--ink); text-decoration: none; border-bottom: 1px dotted var(--rule); }}
    table a:hover {{ color: var(--accent); border-bottom-color: var(--accent); }}
    footer {{
      margin-top: 28px; padding-top: 12px; border-top: 1px solid var(--rule);
      font-size: 0.74rem; color: var(--muted);
    }}
    .slot-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 14px; margin-bottom: 24px; }}
    .slot-card {{ background: var(--card); border: 1px solid var(--rule); border-top: 3px solid var(--positive); padding: 16px 18px; }}
    .slot-tag {{ font-size: 0.72rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: var(--positive); }}
    .slot-card h4 {{ font-family: Georgia, serif; font-size: 1.15rem; margin: 4px 0; }}
    .slot-meta {{ font-size: 0.88rem; color: var(--muted); margin: 0 0 10px; }}
    .slot-card a {{ font-size: 0.88rem; font-weight: 600; color: var(--accent); text-decoration: none; }}
  </style>
  <link rel="alternate" type="application/rss+xml" title="El Acta · NBA" href="./feed.xml" />
</head>
<body>
  <main class="wrap">
    <header>
      <div class="kicker">Archivo y edición diaria · NBA</div>
      <h1>{_esc(BRAND_NAME)}</h1>
      <div class="tagline">{_esc(BRAND_TAGLINE)}</div>
    </header>

    <article class="hero">
      <div class="hero-tag">Última edición publicada</div>
      <h2>Jornada del {_esc(_fecha_es(latest["date"]))}</h2>
      <p class="hero-sub">{latest["games_count"]} partidos analizados · Quinteto en media pista, 6 líderes, duelos 2 vs 2, tabla y agenda {_esc(latest.get("tz_label", "CET"))}.</p>
      {mvp_block}
      <div class="actions">
        <a class="btn" href="./nba/ultima/index.html">Leer briefing completo</a>
        {social_btn}
      </div>
    </article>

    {slots_section}

    <section>
      <h3>Archivo de ediciones ({len(editions_meta)})</h3>
      <table>
        <thead>
          <tr><th>Jornada NBA</th><th class="num">Part.</th><th>MVP ganador</th><th class="num">Carrusel</th><th class="num">Lupa</th></tr>
        </thead>
        <tbody>
          {"".join(rows)}
        </tbody>
      </table>
    </section>

    <footer>
      Compilado el {_esc(now_es.strftime("%d/%m/%Y %H:%M %Z"))}. Datos verificados de box score oficial antes de cada publicación · <a href="./feed.xml" style="color:inherit;">RSS</a> · <a href="./privacidad/index.html" style="color:inherit;">Privacidad</a> · <a href="./terminos/index.html" style="color:inherit;">Términos</a>.
    </footer>
  </main>
</body>
</html>'''


def _render_404() -> str:
    p = PALETTE
    return f'''<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Página no encontrada · {_esc(BRAND_NAME)}</title>
  <style>
    body {{
      margin: 0; min-height: 100vh; display: grid; place-items: center;
      background: {p["paper"]}; color: {p["ink"]};
      font-family: system-ui, -apple-system, sans-serif; padding: 20px;
    }}
    .box {{
      max-width: 460px; background: {p["card"]}; border: 1px solid {p["rule"]};
      border-top: 4px solid {p["accent"]}; padding: 28px; text-align: center;
    }}
    h1 {{ font-family: Georgia, serif; margin: 0 0 8px; }}
    p {{ color: {p["muted"]}; font-size: 0.92rem; }}
    a {{
      display: inline-block; margin-top: 10px; padding: 9px 16px;
      background: {p["ink"]}; color: {p["paper"]}; text-decoration: none;
      font-weight: 700; font-size: 0.85rem;
    }}
  </style>
</head>
<body>
  <div class="box">
    <h1>404 · Acta no encontrada</h1>
    <p>Esa jornada no existe todavía o cambió de dirección.</p>
    <a href="/">Ir a la portada</a>
  </div>
</body>
</html>'''


def _render_legal_page(title: str, heading: str, body_html: str, noindex: bool) -> str:
    robots_meta = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots_meta}
  <title>{_esc(title)} · {_esc(BRAND_NAME)}</title>
  <style>{_render_slot_css()}</style>
</head>
<body>
  <main class="wrap">
    <nav class="nav">
      <a href="../index.html">← Portada y archivo</a>
    </nav>
    <article class="card">
      <div class="kicker">Información legal · {_esc(BRAND_NAME)}</div>
      <h1>{_esc(heading)}</h1>
      <div class="copy" style="margin-top:16px;">{body_html}</div>
    </article>
    <footer>{_esc(BRAND_NAME)} · {_esc(BRAND_TAGLINE)}</footer>
  </main>
</body>
</html>"""


def build_site(nba_root: Path | None = None, out_dir: Path | None = None, noindex: bool | None = None) -> dict:
    editions = list_nba_editions(nba_root)
    if not editions:
        raise RuntimeError("No hay ediciones NBA compiladas en content/nba/.")

    dist = out_dir or (ROOT / "dist")
    if dist.exists():
        shutil.rmtree(dist)
    nba_dist = dist / "nba"
    nba_dist.mkdir(parents=True, exist_ok=True)

    if noindex is None:
        noindex = os.environ.get("SITE_NOINDEX", "0").strip() == "1"

    editions_meta: list[dict] = []
    lupa_count = 0
    for d_str, src_dir in editions:
        _copy_edition(src_dir, nba_dist / d_str)
        data = json.loads((src_dir / "edition.json").read_text(encoding="utf-8"))
        lupa_meta = _copy_lupa(src_dir, nba_dist / d_str, d_str, noindex=noindex)
        _copy_historico(src_dir, nba_dist / d_str, d_str, noindex=noindex)
        if lupa_meta:
            lupa_count += 1
        editions_meta.append({
            "date": d_str,
            "games_count": len(data.get("games") or []),
            "mvp": data.get("mvp"),
            "has_social": (src_dir / "social" / "index.html").exists(),
            "has_lupa": lupa_meta is not None,
            "lupa": lupa_meta,
            "tz_label": _tz_label_from_upcoming(data.get("upcoming_cet") or []),
        })

    # Copia real (sin symlink) para compatibilidad total con Cloudflare
    latest_date, latest_src = editions[0]
    _copy_edition(latest_src, nba_dist / "ultima")
    _copy_lupa(latest_src, nba_dist / "ultima", latest_date, noindex=noindex)

    # Previas CET/CEST bajo /nba/previa/{fecha}/ y /nba/previa/ultima/
    previews_found = _list_nba_previews(nba_root)
    previews_meta: list[dict] = []
    if previews_found:
        previa_root = nba_dist / "previa"
        previa_root.mkdir(parents=True, exist_ok=True)
        for p_date, p_src, p_data in previews_found:
            dst_p = previa_root / p_date
            dst_p.mkdir(parents=True, exist_ok=True)
            for fname in ("previa.json", "previa.txt", "previa_card.png"):
                shutil.copy2(p_src / fname, dst_p / fname)
            pv_path = p_src / "previa_9x16.mp4"
            if pv_path.exists():
                shutil.copy2(pv_path, dst_p / pv_path.name)
            pc_dir = p_src / "carousel"
            if pc_dir.is_dir():
                shutil.copytree(pc_dir, dst_p / "carousel", dirs_exist_ok=True)
            p_text = (p_src / "previa.txt").read_text(encoding="utf-8").strip()
            (dst_p / "index.html").write_text(
                _render_previa_page(p_date, p_data, p_text, noindex=noindex),
                encoding="utf-8",
            )
            previews_meta.append({
                "date": p_date,
                "display_date_es": p_data.get("display_date_es", p_date),
                "tz_label": p_data.get("tz_label", "CET"),
                "games_count": p_data.get("games_count", 0),
                "featured": p_data.get("featured"),
            })
        shutil.copytree(previa_root / previews_found[0][0], previa_root / "ultima", dirs_exist_ok=True)

    # Balance semanal bajo /nba/balance/{week_end}/ y /nba/balance/ultima/
    weekly_found = _list_nba_weekly(nba_root)
    if weekly_found:
        balance_root = nba_dist / "balance"
        balance_root.mkdir(parents=True, exist_ok=True)
        for w_date, w_src, w_data in weekly_found:
            dst_w = balance_root / w_date
            dst_w.mkdir(parents=True, exist_ok=True)
            for fname in ("balance.json", "balance.txt", "qa_report.json"):
                fp = w_src / fname
                if fp.is_file():
                    shutil.copy2(fp, dst_w / fname)
            wv_path = w_src / "balance_9x16.mp4"
            has_video = wv_path.is_file()
            if has_video:
                shutil.copy2(wv_path, dst_w / wv_path.name)
            wc_dir = w_src / "carousel"
            slide_names: list[str] = []
            if wc_dir.is_dir():
                shutil.copytree(wc_dir, dst_w / "carousel", dirs_exist_ok=True)
                slide_names = sorted(p.name for p in wc_dir.glob("slide_*.jpg"))
            (dst_w / "index.html").write_text(
                _render_balance_page(w_date, w_data, slide_names, has_video=has_video, noindex=noindex),
                encoding="utf-8",
            )
        shutil.copytree(balance_root / weekly_found[0][0], balance_root / "ultima", dirs_exist_ok=True)

    # El Mapa NBA bajo /nba/mapa/{fecha}/ y /nba/mapa/ultima/
    mapa_found = _list_nba_mapa(nba_root)
    if mapa_found:
        mapa_root = nba_dist / "mapa"
        mapa_root.mkdir(parents=True, exist_ok=True)
        for m_date, m_src, m_data in mapa_found:
            dst_m = mapa_root / m_date
            dst_m.mkdir(parents=True, exist_ok=True)
            for fname in ("mapa.json", "mapa.txt", "qa_report.json"):
                fp = m_src / fname
                if fp.is_file():
                    shutil.copy2(fp, dst_m / fname)
            mv_path = m_src / "mapa_9x16.mp4"
            has_video = mv_path.is_file()
            if has_video:
                shutil.copy2(mv_path, dst_m / mv_path.name)
            mc_dir = m_src / "carousel"
            slide_names: list[str] = []
            if mc_dir.is_dir():
                shutil.copytree(mc_dir, dst_m / "carousel", dirs_exist_ok=True)
                slide_names = sorted(p.name for p in mc_dir.glob("slide_*.jpg"))
            (dst_m / "index.html").write_text(
                _render_mapa_page(m_date, m_data, slide_names, has_video=has_video, noindex=noindex),
                encoding="utf-8",
            )
        shutil.copytree(mapa_root / mapa_found[0][0], mapa_root / "ultima", dirs_exist_ok=True)

    # Traspasos / Oficial bajo /nba/oficial/{bundle_id}/ y /nba/oficial/ultima/
    oficial_found = _list_nba_oficial(nba_root)
    if oficial_found:
        of_root = nba_dist / "oficial"
        of_root.mkdir(parents=True, exist_ok=True)
        for o_id, o_src, o_data in oficial_found:
            dst_o = of_root / o_id
            dst_o.mkdir(parents=True, exist_ok=True)
            for fname in ("oficial.json", "oficial.txt", "qa_report.json"):
                fp = o_src / fname
                if fp.is_file():
                    shutil.copy2(fp, dst_o / fname)
            oc_dir = o_src / "carousel"
            slide_names: list[str] = []
            if oc_dir.is_dir():
                shutil.copytree(oc_dir, dst_o / "carousel", dirs_exist_ok=True)
                slide_names = sorted(p.name for p in oc_dir.glob("slide_*.jpg"))
            (dst_o / "index.html").write_text(
                _render_oficial_page(o_id, o_data, slide_names, noindex=noindex),
                encoding="utf-8",
            )
        shutil.copytree(of_root / oficial_found[0][0], of_root / "ultima", dirs_exist_ok=True)

    # Parte médico bajo /nba/parte/{date}/ y /nba/parte/ultima/
    parte_found = _list_nba_parte(nba_root)
    if parte_found:
        pm_root = nba_dist / "parte"
        pm_root.mkdir(parents=True, exist_ok=True)
        for p_date, p_src, p_data in parte_found:
            dst_p = pm_root / p_date
            dst_p.mkdir(parents=True, exist_ok=True)
            for fname in ("parte.json", "parte.txt", "qa_report.json"):
                fp = p_src / fname
                if fp.is_file():
                    shutil.copy2(fp, dst_p / fname)
            pc_dir = p_src / "carousel"
            snames: list[str] = []
            if pc_dir.is_dir():
                shutil.copytree(pc_dir, dst_p / "carousel", dirs_exist_ok=True)
                snames = sorted(p.name for p in pc_dir.glob("slide_*.jpg"))
            (dst_p / "index.html").write_text(_render_parte_page(p_date, p_data, snames, noindex=noindex), encoding="utf-8")
        shutil.copytree(pm_root / parte_found[0][0], pm_root / "ultima", dirs_exist_ok=True)

    # Sección F1 aislada: solo si existe carpeta hermana f1/ y sin romper NBA ante errores
    f1_info = None
    f1_headers = ""
    f1_root = (nba_root.parent / "f1") if nba_root is not None else (ROOT / "content" / "f1")
    if f1_root.is_dir():
        try:
            from core.publisher.f1_site import F1_CACHE_HEADERS, build_f1_section
            f1_res = build_f1_section(dist, f1_root=f1_root, noindex=noindex)
            if f1_res.get("blocks_count", 0) > 0:
                f1_info = f1_res
                f1_headers = F1_CACHE_HEADERS
        except Exception as exc:
            print(f"[WARN] Sección F1 omitida en build_site para proteger NBA: {exc}")

    latest_lupa = next((em["lupa"] for em in editions_meta if em.get("lupa")), None)
    latest_previa = previews_meta[0] if previews_meta else None

    (dist / "index.html").write_text(
        _render_home(editions_meta, noindex=noindex, latest_lupa=latest_lupa, latest_previa=latest_previa),
        encoding="utf-8",
    )
    (dist / "404.html").write_text(_render_404(), encoding="utf-8")

    contact_email = "elactadeportivo@gmail.com"
    privacy_html = (
        f"<p><strong>Última actualización:</strong> 29 de diciembre de 2026.</p>"
        f"<p>{_esc(BRAND_NAME)} es una publicación automatizada de resúmenes, análisis y previas de la NBA. "
        f"Esta web estática no utiliza cookies de rastreo ni formularios de registro para visitantes.</p>"
        f"<p><strong>Uso de APIs de terceros (TikTok, YouTube, Meta):</strong> las integraciones se utilizan "
        f"exclusivamente para autorizar y publicar contenido en las cuentas oficiales de {_esc(BRAND_NAME)}. "
        f"No recopilamos, vendemos ni compartimos datos personales de terceros.</p>"
        f"<p><strong>Contacto:</strong> {_esc(contact_email)}</p>"
    )
    terms_html = (
        f"<p><strong>Última actualización:</strong> 29 de diciembre de 2026.</p>"
        f"<p>Al acceder a {_esc(BRAND_NAME)} o a sus perfiles oficiales en redes sociales, aceptas que el contenido "
        f"publicado tiene carácter estrictamente informativo y editorial sobre estadísticas deportivas.</p>"
        f"<p>Los datos mostrados proceden de fuentes estadísticas y se revisan mediante comprobaciones automáticas "
        f"antes de publicarse; no constituyen asesoramiento de ningún tipo. "
        f"La herramienta de publicación está destinada únicamente a la gestión de las cuentas oficiales de {_esc(BRAND_NAME)}.</p>"
        f"<p><strong>Contacto:</strong> {_esc(contact_email)}</p>"
    )
    for slug, title, heading, body in (
        ("privacidad", "Política de privacidad", "Política de privacidad", privacy_html),
        ("terminos", "Términos de servicio", "Términos de servicio", terms_html),
    ):
        legal_dir = dist / slug
        legal_dir.mkdir(parents=True, exist_ok=True)
        (legal_dir / "index.html").write_text(
            _render_legal_page(title, heading, body, noindex=noindex),
            encoding="utf-8",
        )

    public_base = os.environ.get("PUBLIC_SITE_URL", "https://el-acta.eric-mudarra.workers.dev").strip().rstrip("/")
    rss_xml, feed_items = _render_rss_feed(editions_meta, previews_meta, public_base)
    (dist / "feed.xml").write_text(rss_xml, encoding="utf-8")

    headers = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin

/index.html
  Cache-Control: public, max-age=300, must-revalidate

/feed.xml
  Cache-Control: public, max-age=300, must-revalidate

/nba/ultima/*
  Cache-Control: public, max-age=300, must-revalidate

/nba/previa/ultima/*
  Cache-Control: public, max-age=300, must-revalidate

/nba/*/assets/*
  Cache-Control: public, max-age=86400

/nba/*/social/*.mp4
  Cache-Control: public, max-age=86400

/nba/*/lupa/*.mp4
  Cache-Control: public, max-age=86400

/nba/previa/*/*.mp4
  Cache-Control: public, max-age=86400
"""
    (dist / "_headers").write_text(headers + f1_headers, encoding="utf-8")

    robots = "User-agent: *\nDisallow: /\n" if noindex else "User-agent: *\nAllow: /\n"
    (dist / "robots.txt").write_text(robots, encoding="utf-8")

    (dist / "tiktok8hnAoyZErQ8X7WrxtsC2KXZAKWyaMzl6.txt").write_text(
        "tiktok-developers-site-verification=8hnAoyZErQ8X7WrxtsC2KXZAKWyaMzl6", encoding="utf-8"
    )

    total_bytes = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file())
    return {
        "dist": str(dist),
        "latest_date": latest_date,
        "editions_count": len(editions_meta),
        "lupa_count": lupa_count,
        "previews_count": len(previews_meta),
        "feed_items": feed_items,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "noindex": noindex,
        **({"f1": f1_info} if f1_info else {}),
    }
