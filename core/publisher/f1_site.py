from __future__ import annotations

import html
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core.config import BRAND_NAME, CONTENT_DIR, TIMEZONE_ES, get_theme

BLOCK_ORDER = ("viernes", "sabado", "carrera", "lupa")
LATEST_PRIORITY = ("lupa", "carrera", "sabado", "viernes")

F1_CACHE_HEADERS = """
/f1/index.html
  Cache-Control: public, max-age=300, must-revalidate

/f1/ultima/*
  Cache-Control: public, max-age=300, must-revalidate

/f1/*/*/*/reel.mp4
  Cache-Control: public, max-age=86400

/f1/*/*/*/carousel/*.jpg
  Cache-Control: public, max-age=86400
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def list_f1_gps(f1_root: Path | None = None) -> list[dict[str, Any]]:
    root = f1_root if f1_root is not None else (CONTENT_DIR / "f1")
    if not root.is_dir():
        return []

    gps: list[dict[str, Any]] = []
    for season_dir in sorted(root.iterdir(), key=lambda p: p.name, reverse=True):
        if not season_dir.is_dir() or not season_dir.name.isdigit():
            continue
        season = int(season_dir.name)
        for gp_dir in season_dir.iterdir():
            if not gp_dir.is_dir():
                continue
            blocks: list[dict[str, Any]] = []
            gp_meta: dict[str, Any] = {}
            for b_name in BLOCK_ORDER:
                b_dir = gp_dir / b_name
                ev_path = b_dir / "event.json"
                html_path = b_dir / "index.html"
                if not (ev_path.is_file() and html_path.is_file()):
                    continue
                try:
                    ev = json.loads(ev_path.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(ev, dict):
                    continue
                c_dir = b_dir / "carousel"
                slide_names = sorted(p.name for p in c_dir.glob("slide_*.jpg")) if c_dir.is_dir() else []
                reel_path = b_dir / "reel.mp4"
                blocks.append({
                    "block": b_name,
                    "block_label": str(ev.get("block_label") or b_name.capitalize()),
                    "headline": str(ev.get("headline") or ""),
                    "subtitle": str(ev.get("subtitle") or ""),
                    "kicker": str(ev.get("kicker") or ""),
                    "src_dir": b_dir,
                    "has_carousel": bool(slide_names),
                    "slide_names": slide_names,
                    "has_reel": reel_path.is_file(),
                })
                if not gp_meta:
                    gp_meta = ev
            if not blocks:
                continue
            try:
                round_num = int(gp_meta.get("round") or 0)
            except (TypeError, ValueError):
                round_num = 0
            gps.append({
                "season": season,
                "round": round_num,
                "gp_slug": gp_dir.name,
                "event_name": str(gp_meta.get("event_name") or gp_dir.name),
                "circuit": str(gp_meta.get("circuit") or ""),
                "locality": str(gp_meta.get("locality") or ""),
                "country": str(gp_meta.get("country") or ""),
                "date_label": str(gp_meta.get("date_label") or ""),
                "race_date": str(gp_meta.get("race_date") or ""),
                "is_sprint": bool(gp_meta.get("is_sprint_weekend")),
                "blocks": blocks,
            })

    gps.sort(key=lambda g: (g["season"], g["round"], g["gp_slug"]), reverse=True)
    return gps


def _base_css() -> str:
    t = get_theme("f1")
    return f"""
    :root {{
      --paper: {t["paper"]};
      --surface: {t["surface"]};
      --card: {t["card"]};
      --zone: {t["zone"]};
      --ink: {t["ink"]};
      --muted: {t["muted"]};
      --rule: {t["rule"]};
      --accent: {t["accent"]};
      --positive: {t["positive"]};
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--paper);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, Roboto, sans-serif;
      line-height: 1.5;
    }}
    .wrap {{ max-width: 960px; margin: 0 auto; padding: 24px 18px 56px; }}
    header {{
      border-top: 6px solid var(--accent);
      background: var(--card);
      border-bottom: 1px solid var(--rule);
    }}
    .head-in {{
      max-width: 960px;
      margin: 0 auto;
      padding: 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .brand {{ font-weight: 800; letter-spacing: 0.04em; text-transform: uppercase; font-size: 0.9rem; }}
    .brand span {{ color: var(--accent); }}
    .nav-links {{ display: flex; gap: 14px; flex-wrap: wrap; font-size: 0.9rem; }}
    a {{ color: var(--ink); text-decoration: none; }}
    a:hover {{ color: var(--accent); }}
    .kicker {{
      font-size: 0.78rem;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: var(--accent);
    }}
    h1 {{ margin: 6px 0 8px; font-size: clamp(1.6rem, 3.2vw, 2.3rem); line-height: 1.15; }}
    h2 {{ margin: 28px 0 12px; font-size: 1.2rem; border-bottom: 1px solid var(--rule); padding-bottom: 6px; }}
    .meta {{ color: var(--muted); font-size: 0.94rem; margin: 0; }}
    .hero {{
      background: var(--card);
      border: 1px solid var(--rule);
      border-radius: 12px;
      padding: 20px;
      margin-bottom: 22px;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
      gap: 14px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--rule);
      border-radius: 12px;
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .card h3 {{ margin: 0; font-size: 1.05rem; }}
    .card p {{ margin: 0; color: var(--muted); font-size: 0.92rem; }}
    .pills {{ display: flex; gap: 6px; flex-wrap: wrap; margin-top: 4px; }}
    .pill {{
      font-size: 0.75rem;
      font-weight: 600;
      padding: 3px 8px;
      border-radius: 999px;
      background: var(--surface);
      border: 1px solid var(--rule);
      color: var(--ink);
    }}
    .pill-accent {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    .btn {{
      display: inline-block;
      padding: 8px 13px;
      border-radius: 8px;
      font-weight: 600;
      font-size: 0.88rem;
      border: 1px solid var(--rule);
      background: var(--surface);
    }}
    .btn-primary {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    .btn-primary:hover {{ opacity: 0.92; color: #fff; }}
    .actions {{ display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; }}
    .slides {{
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
      gap: 8px;
      margin-top: 8px;
    }}
    .slides img {{ width: 100%; border-radius: 6px; border: 1px solid var(--rule); display: block; }}
    video {{ width: 100%; max-width: 300px; border-radius: 10px; border: 1px solid var(--rule); background: #14161A; margin-top: 8px; }}
    table {{ width: 100%; border-collapse: collapse; background: var(--card); border: 1px solid var(--rule); border-radius: 10px; overflow: hidden; }}
    th, td {{ padding: 10px 12px; border-bottom: 1px solid var(--rule); text-align: left; font-size: 0.92rem; }}
    th {{ background: var(--surface); font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }}
    tr:last-child td {{ border-bottom: none; }}
    .mono {{ font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
    footer {{ margin-top: 34px; color: var(--muted); font-size: 0.84rem; border-top: 1px solid var(--rule); padding-top: 14px; }}
    """


def _render_gp_page(gp: dict[str, Any], noindex: bool) -> str:
    robots = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    fmt_tag = "FIN DE SEMANA SPRINT" if gp["is_sprint"] else "GRAN PREMIO"
    cards_html = []
    for b in gp["blocks"]:
        b_name = b["block"]
        pills = [f'<span class="pill">HTML</span>']
        if b["has_carousel"]:
            pills.append(f'<span class="pill">Carrusel {len(b["slide_names"])} JPG</span>')
        if b["has_reel"]:
            pills.append('<span class="pill">Reel 9:16</span>')
        media_preview = ""
        if b["has_reel"] or b["has_carousel"]:
            parts = []
            if b["has_reel"]:
                parts.append(
                    f'<video controls playsinline preload="metadata" src="./{_esc(b_name)}/reel.mp4"></video>'
                )
            if b["has_carousel"]:
                thumbs = "".join(
                    f'<a href="./{_esc(b_name)}/carousel/{_esc(s)}" target="_blank" rel="noopener">'
                    f'<img loading="lazy" src="./{_esc(b_name)}/carousel/{_esc(s)}" alt="{_esc(b["block_label"])} {_esc(s)}" /></a>'
                    for s in b["slide_names"]
                )
                parts.append(f'<div class="slides">{thumbs}</div>')
            media_preview = (
                '<details style="margin-top:6px;"><summary style="cursor:pointer;font-size:0.86rem;color:var(--muted);">'
                'Ver carrusel y reel</summary>' + "".join(parts) + '</details>'
            )
        cards_html.append(
            f'<article class="card">'
            f'  <div class="kicker">{_esc(b["block_label"])}</div>'
            f'  <h3>{_esc(b["headline"] or b["block_label"])}</h3>'
            f'  <p>{_esc(b["subtitle"])}</p>'
            f'  <div class="pills">{"".join(pills)}</div>'
            f'  <div class="actions">'
            f'    <a class="btn btn-primary" href="./{_esc(b_name)}/index.html">Abrir crónica</a>'
            f'  </div>'
            f'  {media_preview}'
            f'</article>'
        )

    loc = ", ".join(x for x in (gp["circuit"], gp["locality"], gp["country"]) if x)
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots}
  <title>{_esc(BRAND_NAME)} · F1 · {_esc(gp["event_name"])} ({gp["season"]})</title>
  <style>{_base_css()}</style>
</head>
<body>
  <header>
    <div class="head-in">
      <div class="brand">{_esc(BRAND_NAME)} <span>· FÓRMULA 1</span></div>
      <nav class="nav-links">
        <a href="../../index.html">← Archivo F1</a>
        <a href="../../../index.html">Portada NBA</a>
      </nav>
    </div>
  </header>
  <main class="wrap">
    <section class="hero">
      <div class="kicker">{gp["season"]} · RONDA {gp["round"]:02d} · {fmt_tag}</div>
      <h1>{_esc(gp["event_name"])}</h1>
      <p class="meta">{_esc(loc)}{(" · " + _esc(gp["date_label"])) if gp["date_label"] else ""}</p>
    </section>
    <section>
      <h2>Bloques publicados</h2>
      <div class="grid">{"".join(cards_html)}</div>
    </section>
    <footer>{_esc(BRAND_NAME)} · Datos verificados (parada en cajón y paso por pit lane) · {_esc(gp["season"])}.</footer>
  </main>
</body>
</html>
"""


def _render_f1_home(gps: list[dict[str, Any]], latest_block: str, noindex: bool) -> str:
    robots = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    now_es = datetime.now(ZoneInfo(TIMEZONE_ES)).strftime("%d/%m/%Y %H:%M")
    latest = gps[0]
    block_links = " ".join(
        f'<a class="btn" href="./{latest["season"]}/{_esc(latest["gp_slug"])}/{_esc(b["block"])}/index.html">{_esc(b["block_label"])}</a>'
        for b in latest["blocks"]
    )
    rows = []
    for gp in gps:
        b_links = " · ".join(
            f'<a href="./{gp["season"]}/{_esc(gp["gp_slug"])}/{_esc(b["block"])}/index.html">{_esc(b["block_label"])}</a>'
            for b in gp["blocks"]
        )
        fmt = '<span class="pill pill-accent">Sprint</span>' if gp["is_sprint"] else '<span class="pill">Normal</span>'
        rows.append(
            f'<tr>'
            f'  <td class="mono">{gp["season"]} · R{gp["round"]:02d}</td>'
            f'  <td><a href="./{gp["season"]}/{_esc(gp["gp_slug"])}/index.html"><strong>{_esc(gp["event_name"])}</strong></a></td>'
            f'  <td>{fmt}</td>'
            f'  <td>{b_links}</td>'
            f'</tr>'
        )
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots}
  <title>{_esc(BRAND_NAME)} · Fórmula 1</title>
  <style>{_base_css()}</style>
</head>
<body>
  <header>
    <div class="head-in">
      <div class="brand">{_esc(BRAND_NAME)} <span>· FÓRMULA 1</span></div>
      <nav class="nav-links">
        <a href="../index.html">← Portada NBA</a>
      </nav>
    </div>
  </header>
  <main class="wrap">
    <section class="hero">
      <div class="kicker">ÚLTIMO GRAN PREMIO · {latest["season"]} · R{latest["round"]:02d}</div>
      <h1>{_esc(latest["event_name"])}</h1>
      <p class="meta">{_esc(latest["circuit"])}{(" · " + _esc(latest["date_label"])) if latest["date_label"] else ""}</p>
      <div class="actions">
        <a class="btn btn-primary" href="./{latest["season"]}/{_esc(latest["gp_slug"])}/{_esc(latest_block)}/index.html">Ir al último bloque</a>
        <a class="btn" href="./{latest["season"]}/{_esc(latest["gp_slug"])}/index.html">Ver GP completo</a>
        {block_links}
      </div>
    </section>
    <section>
      <h2>Archivo de Grandes Premios</h2>
      <table>
        <thead>
          <tr><th>Ronda</th><th>Gran Premio</th><th>Formato</th><th>Bloques</th></tr>
        </thead>
        <tbody>{"".join(rows)}</tbody>
      </table>
    </section>
    <footer>Actualizado: {_esc(now_es)} CET/CEST · {_esc(BRAND_NAME)} · Sección Fórmula 1.</footer>
  </main>
</body>
</html>
"""


def _render_latest_redirect(target_rel: str, title: str, noindex: bool) -> str:
    robots = '<meta name="robots" content="noindex, nofollow" />' if noindex else ""
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  {robots}
  <meta http-equiv="refresh" content="0; url={_esc(target_rel)}" />
  <title>{_esc(title)}</title>
</head>
<body style="font-family:sans-serif;padding:24px;background:#E6E8EB;color:#14161A;">
  <p>Redirigiendo al último bloque de Fórmula 1: <a href="{_esc(target_rel)}">{_esc(title)}</a>.</p>
</body>
</html>
"""


def _copy_block(src_dir: Path, dst_dir: Path) -> None:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("event.json", "index.html", "reel.mp4"):
        fp = src_dir / fname
        if fp.is_file():
            shutil.copy2(fp, dst_dir / fname)
    c_src = src_dir / "carousel"
    if c_src.is_dir():
        c_dst = dst_dir / "carousel"
        c_dst.mkdir(parents=True, exist_ok=True)
        for item in c_src.iterdir():
            if item.is_file() and (item.name == "manifest.json" or item.name.endswith(".jpg")):
                shutil.copy2(item, c_dst / item.name)


def build_f1_section(
    dist_dir: Path,
    f1_root: Path | None = None,
    noindex: bool = False,
) -> dict[str, Any]:
    gps = list_f1_gps(f1_root)
    if not gps:
        return {"gps_count": 0, "blocks_count": 0, "latest_gp": None, "latest_block": None, "max_file_mb": 0.0}

    f1_dist = dist_dir / "f1"
    f1_dist.mkdir(parents=True, exist_ok=True)
    blocks_count = 0

    for gp in gps:
        gp_dst = f1_dist / str(gp["season"]) / gp["gp_slug"]
        gp_dst.mkdir(parents=True, exist_ok=True)
        for b in gp["blocks"]:
            _copy_block(b["src_dir"], gp_dst / b["block"])
            blocks_count += 1
        (gp_dst / "index.html").write_text(_render_gp_page(gp, noindex=noindex), encoding="utf-8")

    latest = gps[0]
    available = {b["block"] for b in latest["blocks"]}
    latest_block = next((b for b in LATEST_PRIORITY if b in available), latest["blocks"][-1]["block"])

    (f1_dist / "index.html").write_text(_render_f1_home(gps, latest_block, noindex=noindex), encoding="utf-8")

    ultima_dir = f1_dist / "ultima"
    ultima_dir.mkdir(parents=True, exist_ok=True)
    target_rel = f"../{latest['season']}/{latest['gp_slug']}/{latest_block}/index.html"
    (ultima_dir / "index.html").write_text(
        _render_latest_redirect(target_rel, f"{latest['event_name']} ({latest_block})", noindex=noindex),
        encoding="utf-8",
    )

    max_bytes = max((f.stat().st_size for f in f1_dist.rglob("*") if f.is_file()), default=0)
    return {
        "gps_count": len(gps),
        "blocks_count": blocks_count,
        "latest_gp": f"{latest['season']}/{latest['gp_slug']}",
        "latest_block": latest_block,
        "max_file_mb": round(max_bytes / (1024 * 1024), 2),
    }
