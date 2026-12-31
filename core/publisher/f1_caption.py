from __future__ import annotations

import re
from typing import Any

MAX_TG_CAPTION_UTF16 = 1024
MAX_IG_CAPTION_LEN = 2200
MAX_YT_TITLE_LEN = 100
MAX_YT_DESC_BYTES = 4900

IG_HASHTAGS = "#F1 #Formula1 #ElActa #F1Espana"
YT_HASHTAGS = "#F1 #Formula1 #ElActa #Shorts"


def utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def truncate_utf16(text: str, limit: int) -> str:
    if utf16_len(text) <= limit:
        return text
    budget = max(0, limit - 1)
    out: list[str] = []
    used = 0
    for ch in text:
        w = utf16_len(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    clipped = "".join(out)
    cut = max(clipped.rfind("\n"), clipped.rfind(" "))
    if cut > len(clipped) // 2:
        clipped = clipped[:cut]
    return clipped.rstrip() + "…"


def _clean_line(text: Any) -> str:
    s = str(text or "").replace("<", "").replace(">", "")
    return re.sub(r"\s+", " ", s).strip()


def _truncate_utf8(text: str, max_bytes: int) -> str:
    enc = text.encode("utf-8")
    if len(enc) <= max_bytes:
        return text
    return enc[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def block_web_url(public_url: str, season: int | str, gp_slug: str, block: str) -> str:
    base = (public_url or "").strip().rstrip("/")
    if not base:
        return ""
    return f"{base}/f1/{season}/{gp_slug}/{block}/index.html"


def _top_rows(session: dict[str, Any], n: int = 3) -> list[str]:
    rows = session.get("results") or []
    lines: list[str] = []
    for r in rows[:n]:
        if not isinstance(r, dict):
            continue
        pos = _clean_line(r.get("position_label") or r.get("position") or "-")
        name = _clean_line(r.get("name") or r.get("code") or "?")
        team = _clean_line(r.get("team") or "")
        metric = _clean_line(r.get("gap_display") or r.get("time_display") or "")
        if pos in ("1", "P1") and r.get("time_display"):
            metric = _clean_line(r.get("time_display"))
        tail = f" ({metric})" if metric else ""
        team_s = f" · {team}" if team else ""
        lines.append(f"  {pos}. {name}{team_s}{tail}")
    return lines


def _spanish_lines(event: dict[str, Any], compact: bool = False) -> list[str]:
    items = event.get("spanish_focus") or []
    lines: list[str] = []
    for drv in items:
        if not isinstance(drv, dict):
            continue
        name = _clean_line(drv.get("name") or drv.get("code") or "")
        entries = [e for e in (drv.get("entries") or []) if isinstance(e, dict)]
        if not name or not entries:
            continue
        if compact:
            parts = []
            for e in entries[-2:]:
                s_lbl = _clean_line(e.get("session_code") or e.get("session_label") or "")
                pos = _clean_line(e.get("position_label") or "-")
                parts.append(f"{s_lbl} {pos}")
            lines.append(f"  • {name}: {' | '.join(parts)}")
        else:
            parts = []
            for e in entries:
                s_lbl = _clean_line(e.get("session_label") or e.get("session_code") or "")
                pos = _clean_line(e.get("position_label") or "-")
                extra = _clean_line(e.get("gap_display") or e.get("time_display") or "")
                extra_s = f" ({extra})" if extra and extra != pos else ""
                parts.append(f"{s_lbl}: {pos}{extra_s}")
            lines.append(f"  • {name} — {' · '.join(parts)}")
    return lines


def _lupa_lines(event: dict[str, Any], max_insights: int = 3) -> list[str]:
    lp = event.get("lupa") if isinstance(event.get("lupa"), dict) else {}
    out: list[str] = []
    for ins in (lp.get("insights") or [])[:max_insights]:
        txt = _clean_line(ins)
        if txt:
            out.append(f"  • {txt}")
    fl = lp.get("fastest_lap") if isinstance(lp.get("fastest_lap"), dict) else {}
    if fl.get("name") and fl.get("time"):
        lap_s = f" (V{fl['lap']})" if fl.get("lap") else ""
        out.append(f"  • Vuelta rápida: {_clean_line(fl['name'])} — {_clean_line(fl['time'])}{lap_s}")
    f_stops = lp.get("fastest_stops") or []
    if f_stops and isinstance(f_stops[0], dict):
        st = f_stops[0]
        if st.get("duration_sec") is not None and st.get("name"):
            metric_lbl = _clean_line(lp.get("pit_metric_label") or "Parada en cajón (s)")
            # Si el métrico es paso por pit lane o parada en cajón lo conservamos literal
            short_lbl = "Paso por pit lane más rápido" if "pit lane" in metric_lbl.lower() else "Parada en cajón más rápida"
            lap_s = f" (V{st['lap']})" if st.get("lap") else ""
            out.append(f"  • {short_lbl}: {_clean_line(st['name'])} ({_clean_line(st.get('team'))}) — {st['duration_sec']} s{lap_s}")
    gainers = lp.get("biggest_gainers") or []
    if gainers and isinstance(gainers[0], dict) and gainers[0].get("gain"):
        g = gainers[0]
        line_g = f"Mayor remontada: {_clean_line(g.get('name'))} (+{g['gain']}, P{g.get('grid')} → P{g.get('finish')})"
        if not any("Mayor remontada" in x for x in out):
            out.append(f"  • {line_g}")
    return out


def _standings_lines(event: dict[str, Any], top_n: int = 3) -> list[str]:
    st = event.get("standings") if isinstance(event.get("standings"), dict) else {}
    drivers = st.get("drivers") or []
    out: list[str] = []
    for d in drivers[:top_n]:
        if not isinstance(d, dict):
            continue
        pos = _clean_line(d.get("position") or d.get("pos") or "-")
        name = _clean_line(d.get("name") or d.get("code") or "?")
        pts = d.get("points") if d.get("points") is not None else d.get("pts")
        pts_s = f" — {pts} pts" if pts is not None else ""
        out.append(f"  {pos}. {name}{pts_s}")
    return out


def build_social_caption(
    event: dict[str, Any],
    public_url: str,
    platform: str = "instagram",
) -> str:
    season = event.get("season", "")
    round_num = int(event.get("round") or 0)
    gp_slug = str(event.get("gp_slug") or "")
    block = str(event.get("block") or "")
    block_label = _clean_line(event.get("block_label") or block.capitalize())
    event_name = _clean_line(event.get("event_name") or gp_slug)
    headline = _clean_line(event.get("headline") or event_name)
    subtitle = _clean_line(event.get("subtitle") or "")
    circuit = _clean_line(event.get("circuit") or "")
    date_label = _clean_line(event.get("date_label") or "")

    header = f"EL ACTA · FÓRMULA 1 · {block_label.upper()}"
    meta = " · ".join(p for p in [f"R{round_num:02d} {season}" if round_num else str(season), circuit, date_label] if p)

    sections: list[str] = [header, meta, "", headline]
    if subtitle:
        sections.append(subtitle)

    sessions = [s for s in (event.get("sessions") or []) if isinstance(s, dict)]
    if sessions:
        for s in sessions:
            s_lbl = _clean_line(s.get("label_es") or s.get("code") or "Sesión")
            top = _top_rows(s, n=3)
            if top:
                sections.append("")
                sections.append(f"{s_lbl}:")
                sections.extend(top)

    if block == "lupa":
        lp_lines = _lupa_lines(event, max_insights=4)
        if lp_lines:
            sections.append("")
            sections.append("Claves y estrategia:")
            sections.extend(lp_lines)
    elif block == "carrera":
        lp_lines = _lupa_lines(event, max_insights=2)
        if lp_lines:
            sections.append("")
            sections.append("Datos destacados:")
            sections.extend(lp_lines)

    esp = _spanish_lines(event, compact=False)
    if esp:
        sections.append("")
        sections.append("Españoles:")
        sections.extend(esp)

    if block == "carrera":
        std = _standings_lines(event, top_n=3)
        if std:
            sections.append("")
            sections.append("Mundial de pilotos:")
            sections.extend(std)

    url = block_web_url(public_url, season, gp_slug, block)
    sections.append("")
    if platform == "tiktok":
        sections.append("Datos verificados antes de publicar · Más en El Acta.")
    else:
        sections.append("Datos verificados de cronometraje oficial.")
    if url:
        sections.append(url)
    sections.append("")
    sections.append(IG_HASHTAGS)

    body = "\n".join(sections).strip()
    if len(body) <= MAX_IG_CAPTION_LEN:
        return body

    # Recorte limpio conservando cierre, enlace y hashtags
    tail_parts = [p for p in (url, IG_HASHTAGS) if p]
    tail = "\n\n" + "\n\n".join(tail_parts)
    budget = max(0, MAX_IG_CAPTION_LEN - len(tail) - 1)
    cut = body[:budget]
    nl = cut.rfind("\n")
    if nl > budget // 2:
        cut = cut[:nl]
    return cut.rstrip() + "…" + tail


def build_telegram_caption(event: dict[str, Any], public_url: str) -> str:
    season = event.get("season", "")
    round_num = int(event.get("round") or 0)
    gp_slug = str(event.get("gp_slug") or "")
    block = str(event.get("block") or "")
    block_label = _clean_line(event.get("block_label") or block.capitalize())
    event_name = _clean_line(event.get("event_name") or gp_slug)
    headline = _clean_line(event.get("headline") or event_name)

    lines: list[str] = [
        f"EL ACTA · F1 · {block_label.upper()} (R{round_num:02d})",
        f"{event_name} ({season})",
        "",
        headline,
    ]

    sessions = [s for s in (event.get("sessions") or []) if isinstance(s, dict)]
    if sessions:
        last_s = sessions[-1]
        s_lbl = _clean_line(last_s.get("label_es") or last_s.get("code") or "")
        top = _top_rows(last_s, n=3)
        if top:
            lines.append("")
            lines.append(f"{s_lbl}:")
            lines.extend(top)
    elif block == "lupa":
        lp_lines = _lupa_lines(event, max_insights=3)
        if lp_lines:
            lines.append("")
            lines.extend(lp_lines)

    esp = _spanish_lines(event, compact=True)
    if esp:
        lines.append("")
        lines.append("Españoles:")
        lines.extend(esp)

    url = block_web_url(public_url, season, gp_slug, block)
    if url:
        lines.append("")
        lines.append(url)

    return truncate_utf16("\n".join(lines).strip(), MAX_TG_CAPTION_UTF16)


def build_youtube_metadata(
    event: dict[str, Any],
    public_url: str,
    privacy: str = "private",
) -> dict[str, Any]:
    season = event.get("season", "")
    round_num = int(event.get("round") or 0)
    gp_slug = str(event.get("gp_slug") or "")
    block = str(event.get("block") or "")
    block_label = _clean_line(event.get("block_label") or block.capitalize())
    event_name = _clean_line(event.get("event_name") or gp_slug)
    headline = _clean_line(event.get("headline") or f"{event_name}: {block_label}")

    core = f"{headline} ({season})"
    if event_name.lower() not in core.lower():
        core = f"{event_name} {season}: {headline}"

    title = ""
    for suffix in (" | El Acta #Shorts", " #Shorts"):
        if len(core) + len(suffix) <= MAX_YT_TITLE_LEN:
            title = core + suffix
            break
    if not title:
        suffix = "… #Shorts"
        cut = core[: MAX_YT_TITLE_LEN - len(suffix)]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        title = cut.rstrip(" ,;:·-") + suffix

    raw_body = build_social_caption(event, public_url="", platform="instagram")
    # Reemplazar hashtags IG por hashtags YT Shorts
    if raw_body.endswith(IG_HASHTAGS):
        raw_body = raw_body[: -len(IG_HASHTAGS)].rstrip()

    url = block_web_url(public_url, season, gp_slug, block)
    tail_parts = [p for p in (url, YT_HASHTAGS) if p]
    tail = "\n\n" + "\n\n".join(tail_parts)
    full = raw_body + tail
    if len(full.encode("utf-8")) > MAX_YT_DESC_BYTES:
        budget = MAX_YT_DESC_BYTES - len(tail.encode("utf-8"))
        full = _truncate_utf8(raw_body, budget) + tail

    tags: list[str] = ["F1", "Formula 1", "El Acta", event_name, block_label, str(season)]
    if event.get("country"):
        tags.append(str(event["country"]))
    if event.get("circuit"):
        tags.append(str(event["circuit"]))
    for drv in (event.get("spanish_focus") or []):
        if isinstance(drv, dict) and drv.get("name"):
            tags.append(str(drv["name"]))
    sessions = event.get("sessions") or []
    if sessions and isinstance(sessions[-1], dict):
        rows = sessions[-1].get("results") or []
        if rows and isinstance(rows[0], dict) and rows[0].get("name"):
            tags.append(str(rows[0]["name"]))

    dedup_tags: list[str] = []
    seen: set[str] = set()
    for t in tags:
        ct = _clean_line(t).replace(",", "")[:60].strip()
        if ct and ct.lower() not in seen:
            seen.add(ct.lower())
            dedup_tags.append(ct)

    return {
        "snippet": {
            "title": title,
            "description": full,
            "tags": dedup_tags[:20],
            "categoryId": "17",
            "defaultLanguage": "es",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }
