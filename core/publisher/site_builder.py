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


def _render_home(editions_meta: list[dict], noindex: bool) -> str:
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

    rows = []
    for em in editions_meta:
        m = em.get("mvp")
        mvp_txt = f"{_esc(m['name'])} ({_esc(m['team'])}) · {m['pts']}p/{m['reb']}r/{m['ast']}a" if m else "—"
        soc_link = (
            f'<a href="./nba/{_esc(em["date"])}/social/index.html">4:5</a>'
            if em.get("has_social") else "—"
        )
        rows.append(
            f'<tr>'
            f'  <td class="mono"><a href="./nba/{_esc(em["date"])}/index.html"><strong>{_esc(em["date"])}</strong></a></td>'
            f'  <td class="num">{em["games_count"]}</td>'
            f'  <td>{mvp_txt}</td>'
            f'  <td class="num">{soc_link}</td>'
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
  </style>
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
      <p class="hero-sub">{latest["games_count"]} partidos analizados · Quinteto en media pista, 6 líderes, duelos 2 vs 2, tabla y agenda CET.</p>
      {mvp_block}
      <div class="actions">
        <a class="btn" href="./nba/ultima/index.html">Leer briefing completo</a>
        {social_btn}
      </div>
    </article>

    <section>
      <h3>Archivo de ediciones ({len(editions_meta)})</h3>
      <table>
        <thead>
          <tr><th>Jornada NBA</th><th class="num">Part.</th><th>MVP ganador</th><th class="num">Carrusel</th></tr>
        </thead>
        <tbody>
          {"".join(rows)}
        </tbody>
      </table>
    </section>

    <footer>
      Compilado el {_esc(now_es.strftime("%d/%m/%Y %H:%M CET"))}. Datos verificados de box score oficial antes de cada publicación.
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


def build_site(nba_root: Path | None = None, out_dir: Path | None = None, noindex: bool | None = None) -> dict:
    editions = list_nba_editions(nba_root)
    if not editions:
        raise RuntimeError("No hay ediciones NBA compiladas en content/nba/.")

    dist = out_dir or (ROOT / "dist")
    if dist.exists():
        shutil.rmtree(dist)
    nba_dist = dist / "nba"
    nba_dist.mkdir(parents=True, exist_ok=True)

    editions_meta: list[dict] = []
    for d_str, src_dir in editions:
        _copy_edition(src_dir, nba_dist / d_str)
        data = json.loads((src_dir / "edition.json").read_text(encoding="utf-8"))
        editions_meta.append({
            "date": d_str,
            "games_count": len(data.get("games") or []),
            "mvp": data.get("mvp"),
            "has_social": (src_dir / "social" / "index.html").exists(),
        })

    # Copia real (sin symlink) para compatibilidad total con Cloudflare
    latest_date, latest_src = editions[0]
    _copy_edition(latest_src, nba_dist / "ultima")

    if noindex is None:
        noindex = os.environ.get("SITE_NOINDEX", "0").strip() == "1"

    (dist / "index.html").write_text(_render_home(editions_meta, noindex=noindex), encoding="utf-8")
    (dist / "404.html").write_text(_render_404(), encoding="utf-8")

    headers = """/*
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin

/index.html
  Cache-Control: public, max-age=300, must-revalidate

/nba/ultima/*
  Cache-Control: public, max-age=300, must-revalidate

/nba/*/assets/*
  Cache-Control: public, max-age=86400
"""
    (dist / "_headers").write_text(headers, encoding="utf-8")

    robots = "User-agent: *\nDisallow: /\n" if noindex else "User-agent: *\nAllow: /\n"
    (dist / "robots.txt").write_text(robots, encoding="utf-8")

    total_bytes = sum(f.stat().st_size for f in dist.rglob("*") if f.is_file())
    return {
        "dist": str(dist),
        "latest_date": latest_date,
        "editions_count": len(editions_meta),
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "noindex": noindex,
    }
