from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from core.config import BRAND_NAME, BRAND_TAGLINE, get_theme


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _fmt_pos(label: Any) -> str:
    txt = str(label if label is not None else "—").strip()
    if not txt or txt == "—":
        return "—"
    return f"P{txt}" if txt.isdigit() else txt


def _spanish_identifiers(event: dict[str, Any]) -> tuple[set[str], set[str]]:
    nums: set[str] = set()
    codes: set[str] = set()
    for sp in event.get("spanish_focus") or []:
        if sp.get("number"):
            nums.add(str(sp["number"]).strip())
        if sp.get("code"):
            codes.add(str(sp["code"]).upper().strip())
    return nums, codes


def _is_spanish_row(row: dict[str, Any], sp_nums: set[str], sp_codes: set[str]) -> bool:
    num = str(row.get("number") or "").strip()
    code = str(row.get("code") or "").upper().strip()
    return (bool(num) and num in sp_nums) or (bool(code) and code in sp_codes)


def _render_nav(event: dict[str, Any]) -> str:
    current = event.get("block", "")
    items = []
    for item in event.get("blocks_nav", []):
        bid = str(item.get("id") or "")
        lbl = str(item.get("label") or bid)
        cls = "nav-tab active" if bid == current else "nav-tab"
        items.append(f'<a class="{cls}" href="../{_esc(bid)}/index.html">{_esc(lbl)}</a>')
    if not items:
        return ""
    return f'<nav class="block-nav" aria-label="Bloques del Gran Premio">{"".join(items)}</nav>'


def _render_spanish_cards(focus: list[dict[str, Any]]) -> str:
    if not focus:
        return ""
    cards = []
    for sp in focus:
        entries = sp.get("entries") or []
        if not entries:
            body = '<p class="muted">Sin datos registrados en este bloque.</p>'
        else:
            pills = []
            for e in entries:
                pos_txt = _fmt_pos(e.get("position_label"))
                extra = []
                if e.get("grid") and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"P{e['grid']} -> {pos_txt}")
                if e.get("points") not in (None, "", "0", 0) and e.get("session_code") in ("RACE", "SPR"):
                    extra.append(f"{e['points']} pts")
                if e.get("time_display") and e["time_display"] != "—":
                    extra.append(str(e["time_display"]))
                meta_line = " · ".join(extra) if extra else str(e.get("gap_display") or e.get("status_display") or "")
                pills.append(
                    f'<div class="sp-row">'
                    f'<span class="sp-code">{_esc(e.get("session_label") or e.get("session_code"))}</span>'
                    f'<span class="sp-pos">{_esc(pos_txt)}</span>'
                    f'<span class="sp-meta">{_esc(meta_line)}</span>'
                    f'</div>'
                )
            body = "".join(pills)

        st_html = ""
        st = sp.get("standings")
        if st:
            st_html = (
                f'<div class="sp-standing">Mundial: <strong>{_esc(_fmt_pos(st.get("position")))}</strong> '
                f'· {_esc(st.get("points"))} pts</div>'
            )

        accent_bar = (entries[0].get("team_color") if entries else None) or "#4B525C"
        cards.append(
            f'<div class="card sp-card" style="border-left:4px solid {_esc(accent_bar)}">'
            f'<div class="sp-head">'
            f'<span class="dorsal">{_esc(sp.get("number") or "—")}</span>'
            f'<div><div class="sp-name">{_esc(sp.get("name"))}</div>'
            f'<div class="sp-team">{_esc(sp.get("code"))} · Seguimiento español</div></div>'
            f'</div>{body}{st_html}</div>'
        )
    return f'<section class="section"><h2 class="sec-title">Españoles</h2><div class="grid-2">{"".join(cards)}</div></section>'


def _render_podium(session: dict[str, Any]) -> str:
    rows = [r for r in session.get("results", []) if r.get("position") in (1, 2, 3)]
    by_pos = {r["position"]: r for r in rows}
    if not all(k in by_pos for k in (1, 2, 3)):
        return ""
    ordered = [by_pos[2], by_pos[1], by_pos[3]]
    cards = []
    for r in ordered:
        is_win = r.get("position") == 1
        cls = "podium-card winner" if is_win else "podium-card"
        tc = _esc(r.get("team_color", "#4B525C"))
        cards.append(
            f'<div class="{cls}" style="border-top:4px solid {tc}">'
            f'<div class="pod-pos">P{_esc(r.get("position"))}</div>'
            f'<div class="pod-num">#{_esc(r.get("number"))} · {_esc(r.get("code"))}</div>'
            f'<div class="pod-name">{_esc(r.get("name"))}</div>'
            f'<div class="pod-team">{_esc(r.get("team"))}</div>'
            f'<div class="pod-time mono">{_esc(r.get("time_display") or r.get("gap_display") or "—")}</div>'
            f'</div>'
        )
    return f'<div class="podium">{"".join(cards)}</div>'


def _render_starting_grid(
    session: dict[str, Any],
    event: dict[str, Any],
    mode: str = "qualy",
) -> str:
    """Parrilla de salida escalonada en dos columnas sobre asfalto gris con corchetes blancos."""
    results = list(session.get("results") or [])
    if not results:
        return ""

    sp_nums, sp_codes = _spanish_identifiers(event)
    placed: list[dict[str, Any]] = []
    tail: list[dict[str, Any]] = []

    if mode == "race_grid":
        for r in results:
            g = r.get("grid")
            if isinstance(g, int) and g > 0:
                placed.append(r)
            else:
                tail.append(r)
        if not placed:
            return ""
        placed.sort(key=lambda r: int(r["grid"]))
        title = f"Parrilla de salida ({len(results)} pilotos)"
        subtitle = "Orden real de salida del Gran Premio (incluye sanciones y salidas desde pit lane)"
        tail_title = "Salen desde pit lane / sin cajón asignado"
    else:
        for r in results:
            pos = r.get("position")
            if isinstance(pos, int) and pos > 0:
                placed.append(r)
            else:
                tail.append(r)
        if not placed:
            return ""
        placed.sort(key=lambda r: int(r["position"]))
        title = f"Parrilla provisional ({len(results)} pilotos)"
        subtitle = "Según la clasificación oficial (antes de posibles sanciones)"
        tail_title = "Sin tiempo / no clasificados en sesión"

    slots_html: list[str] = []
    for idx, r in enumerate(placed):
        grid_pos = int(r["grid"]) if mode == "race_grid" else int(r["position"])
        is_even = (idx % 2 == 1)
        is_pole = (idx == 0)
        is_es = _is_spanish_row(r, sp_nums, sp_codes)
        cls_list = ["grid-slot"]
        if is_even:
            cls_list.append("even")
        if is_pole:
            cls_list.append("pole")
        if is_es:
            cls_list.append("is-spanish")

        if mode == "race_grid":
            fin_txt = _fmt_pos(r.get("position_label"))
            gain = r.get("gain")
            if not r.get("is_classified", True):
                meta_right = _esc(r.get("status_display") or fin_txt)
            elif isinstance(gain, int) and gain > 0:
                meta_right = f'Meta {_esc(fin_txt)} <span class="delta pos">+{gain}</span>'
            elif isinstance(gain, int) and gain < 0:
                meta_right = f'Meta {_esc(fin_txt)} <span class="delta neg">{gain}</span>'
            else:
                meta_right = f'Meta {_esc(fin_txt)}'
            sub_val = f'#{_esc(r.get("number"))} · {_esc(r.get("code"))}'
        else:
            q_time = r.get("time_display") or "—"
            seg_lbl = r.get("status_display") or ""
            meta_right = _esc(q_time)
            sub_val = _esc(seg_lbl) if seg_lbl else f'#{_esc(r.get("number"))}'

        es_pill = ' <span class="es-pill">ES</span>' if is_es else ""
        tc = _esc(r.get("team_color") or "#4B525C")
        slots_html.append(
            f'<div class="{" ".join(cls_list)}">'
            f'<div class="slot-inner" style="border-left:5px solid {tc}">'
            f'<div class="slot-top">'
            f'<span class="slot-pos mono">P{grid_pos}</span>'
            f'<span class="slot-code mono muted">{sub_val}</span>'
            f'</div>'
            f'<div class="slot-name">{_esc(r.get("name"))}{es_pill}</div>'
            f'<div class="slot-bottom">'
            f'<span class="slot-team muted">{_esc(r.get("team"))}</span>'
            f'<span class="slot-metric mono">{meta_right}</span>'
            f'</div>'
            f'</div>'
            f'</div>'
        )

    tail_html = ""
    if tail:
        t_items = []
        for r in tail:
            lbl_code = "PL" if mode == "race_grid" else str(r.get("position_label") or "NC")
            is_es = _is_spanish_row(r, sp_nums, sp_codes)
            es_pill = ' <span class="es-pill">ES</span>' if is_es else ""
            es_cls = " is-spanish" if is_es else ""
            tc = _esc(r.get("team_color") or "#4B525C")
            t_items.append(
                f'<div class="tail-item{es_cls}" style="border-left:4px solid {tc}">'
                f'<span class="slot-pos mono">{_esc(lbl_code)}</span>'
                f'<strong>{_esc(r.get("name"))}</strong>{es_pill}'
                f'<span class="muted"> · {_esc(r.get("team"))}</span>'
                f'<span class="tail-status muted">{_esc(r.get("status_display") or "")}</span>'
                f'</div>'
            )
        tail_html = (
            f'<div class="grid-tail">'
            f'<div class="tail-title">{_esc(tail_title)}</div>'
            f'<div class="tail-list">{"".join(t_items)}</div>'
            f'</div>'
        )

    return (
        f'<section class="section">'
        f'<div class="sec-head">'
        f'<h2 class="sec-title">{_esc(title)}</h2>'
        f'<span class="muted">{_esc(subtitle)}</span>'
        f'</div>'
        f'<div class="asphalt-track">'
        f'<div class="start-line" aria-hidden="true">'
        f'<span class="pole-marker mono">POLE</span>'
        f'<div class="checkers"></div>'
        f'<span class="dir-marker mono">SALIDA ▲</span>'
        f'</div>'
        f'<div class="grid-rows">{"".join(slots_html)}</div>'
        f'{tail_html}'
        f'</div>'
        f'</section>'
    )


def _render_session_table(session: dict[str, Any], event: dict[str, Any]) -> str:
    results = session.get("results") or []
    code = session.get("code", "")
    sp_nums, sp_codes = _spanish_identifiers(event)
    header_meta = " · ".join(
        x for x in (
            f"{len(results)} pilotos" if results else "",
            session.get("date_es"),
            session.get("time_es"),
            f"Fuente: {session.get('source', '')}",
        ) if x
    )
    if not results:
        return (
            f'<section class="section"><div class="sec-head">'
            f'<h2 class="sec-title">{_esc(session.get("label_es"))}</h2>'
            f'<span class="muted">{_esc(header_meta)}</span></div>'
            f'<div class="card"><p class="muted">Aún no hay resultados publicados para esta sesión.</p></div></section>'
        )

    is_race = code in ("RACE", "SPR")
    is_qualy = code == "Q"
    podium_html = _render_podium(session) if is_race else ""

    if is_race:
        thead = '<tr><th>Pos</th><th>Piloto</th><th>Equipo</th><th>Sal.</th><th>V.</th><th>Tiempo / Estado</th><th class="num-col">Pts</th></tr>'
    elif is_qualy:
        thead = '<tr><th>Pos</th><th>Piloto</th><th>Equipo</th><th>Q1</th><th>Q2</th><th class="num-col">Q3 / Mejor</th></tr>'
    else:
        thead = '<tr><th>Pos</th><th>Piloto</th><th>Equipo</th><th>Mejor vuelta</th><th>Dif.</th><th class="num-col">V.</th></tr>'

    trs = []
    for r in results:
        is_es = _is_spanish_row(r, sp_nums, sp_codes)
        row_cls = ' class="row-es"' if is_es else ""
        es_tag = ' <span class="es-pill">ES</span>' if is_es else ""
        tc = _esc(r.get("team_color", "#4B525C"))
        badge = f'<span class="team-dot" style="background:{tc}"></span>'
        pilot = f'{badge}<strong>{_esc(r.get("name"))}</strong> <span class="muted mono">{_esc(r.get("code"))}</span>{es_tag}'
        if is_race:
            gain = r.get("gain")
            gain_html = ""
            if isinstance(gain, int) and gain > 0:
                gain_html = f' <span class="delta pos">+{gain}</span>'
            elif isinstance(gain, int) and gain < 0:
                gain_html = f' <span class="delta neg">{gain}</span>'
            fl_tag = ' <span class="fl-pill">VR</span>' if r.get("fastest_lap_rank") == 1 else ""
            grid_txt = f'P{_esc(r.get("grid"))}' if r.get("grid") else "PL"
            trs.append(
                f'<tr{row_cls}>'
                f'<td class="pos-col mono">{_esc(r.get("position_label"))}{gain_html}</td>'
                f'<td>{pilot}{fl_tag}</td>'
                f'<td class="muted">{_esc(r.get("team"))}</td>'
                f'<td class="mono muted">{grid_txt}</td>'
                f'<td class="mono">{_esc(r.get("laps") or "—")}</td>'
                f'<td class="mono">{_esc(r.get("time_display") or r.get("status_display"))}</td>'
                f'<td class="mono strong num-col">{_esc(r.get("points") or "0")}</td>'
                f'</tr>'
            )
        elif is_qualy:
            segs = r.get("segments") or {}
            best_col = segs.get("q3") or r.get("time_display") or "—"
            trs.append(
                f'<tr{row_cls}>'
                f'<td class="pos-col mono">{_esc(r.get("position_label"))}</td>'
                f'<td>{pilot}</td>'
                f'<td class="muted">{_esc(r.get("team"))}</td>'
                f'<td class="mono muted">{_esc(segs.get("q1") or "—")}</td>'
                f'<td class="mono muted">{_esc(segs.get("q2") or "—")}</td>'
                f'<td class="mono strong num-col">{_esc(best_col)}</td>'
                f'</tr>'
            )
        else:
            trs.append(
                f'<tr{row_cls}>'
                f'<td class="pos-col mono">{_esc(r.get("position_label"))}</td>'
                f'<td>{pilot}</td>'
                f'<td class="muted">{_esc(r.get("team"))}</td>'
                f'<td class="mono strong">{_esc(r.get("time_display") or "—")}</td>'
                f'<td class="mono muted">{_esc(r.get("gap_display") or "—")}</td>'
                f'<td class="mono muted num-col">{_esc(r.get("laps") or "—")}</td>'
                f'</tr>'
            )

    return (
        f'<section class="section">'
        f'<div class="sec-head"><h2 class="sec-title">{_esc(session.get("label_es"))}</h2>'
        f'<span class="muted">{_esc(header_meta)}</span></div>'
        f'{podium_html}'
        f'<div class="card table-wrap"><table><thead>{thead}</thead><tbody>{"".join(trs)}</tbody></table></div>'
        f'</section>'
    )


def _render_duels(duels: list[dict[str, Any]], title: str = "Duelos entre compañeros") -> str:
    if not duels:
        return ""
    cards = []
    for d in duels:
        tc = _esc(d.get("team_color", "#4B525C"))
        cards.append(
            f'<div class="duel-row" style="border-left:4px solid {tc}">'
            f'<div class="duel-team">{_esc(d.get("team"))}</div>'
            f'<div class="duel-body mono">'
            f'<span class="duel-win">{_esc(_fmt_pos(d.get("winner_pos")))} {_esc(d.get("winner_code"))}</span>'
            f'<span class="muted">vs</span>'
            f'<span class="muted">{_esc(_fmt_pos(d.get("loser_pos")))} {_esc(d.get("loser_code"))}</span>'
            f'</div></div>'
        )
    return f'<section class="section"><h2 class="sec-title">{_esc(title)}</h2><div class="grid-2">{"".join(cards)}</div></section>'


def _render_standings(standings: dict[str, list[dict[str, Any]]] | None) -> str:
    if not standings:
        return ""
    drv_rows = standings.get("drivers", [])
    con_rows = standings.get("constructors", [])
    if not drv_rows and not con_rows:
        return ""

    d_rows_html = []
    for d in drv_rows:
        tc = _esc(d.get("team_color", "#4B525C"))
        d_rows_html.append(
            f'<tr><td class="mono pos-col">{_esc(d.get("position"))}</td>'
            f'<td><span class="team-dot" style="background:{tc}"></span>'
            f'<strong>{_esc(d.get("name"))}</strong> <span class="muted mono">{_esc(d.get("code"))}</span></td>'
            f'<td class="mono strong num-col">{_esc(d.get("points"))}</td></tr>'
        )
    c_rows_html = []
    for c in con_rows:
        tc = _esc(c.get("team_color", "#4B525C"))
        c_rows_html.append(
            f'<tr><td class="mono pos-col">{_esc(c.get("position"))}</td>'
            f'<td><span class="team-dot" style="background:{tc}"></span>'
            f'<strong>{_esc(c.get("name"))}</strong></td>'
            f'<td class="mono strong num-col">{_esc(c.get("points"))}</td></tr>'
        )
    return (
        f'<section class="section"><h2 class="sec-title">Mundiales tras este GP</h2>'
        f'<div class="grid-2">'
        f'<div class="card table-wrap"><div class="subhead">Pilotos ({len(drv_rows)})</div>'
        f'<table><thead><tr><th>Pos</th><th>Piloto</th><th class="num-col">Pts</th></tr></thead><tbody>{"".join(d_rows_html)}</tbody></table></div>'
        f'<div class="card table-wrap"><div class="subhead">Constructores ({len(con_rows)})</div>'
        f'<table><thead><tr><th>Pos</th><th>Escudería</th><th class="num-col">Pts</th></tr></thead><tbody>{"".join(c_rows_html)}</tbody></table></div>'
        f'</div></section>'
    )


def _render_lupa(lupa: dict[str, Any] | None, full: bool) -> str:
    if not lupa or not full:
        return ""

    parts: list[str] = []

    insights = lupa.get("insights") or []
    if insights:
        lis = "".join(f"<li>{_esc(txt)}</li>" for txt in insights)
        parts.append(
            f'<section class="section"><h2 class="sec-title">Lectura rápida del GP</h2>'
            f'<div class="card"><ul class="insights">{lis}</ul></div></section>'
        )

    fl = lupa.get("fastest_lap")
    gainers = lupa.get("biggest_gainers") or []
    stops = lupa.get("fastest_stops") or []
    pit_lbl = str(lupa.get("pit_metric_label") or "Parada en cajón (s)")
    kpi_cards = []
    if fl:
        kpi_cards.append(
            f'<div class="card kpi"><div class="kpi-lbl">Vuelta rápida</div>'
            f'<div class="kpi-val mono">{_esc(fl.get("time"))}</div>'
            f'<div class="muted">{_esc(fl.get("name"))} · vuelta {_esc(fl.get("lap"))}</div></div>'
        )
    if gainers:
        bg = gainers[0]
        kpi_cards.append(
            f'<div class="card kpi"><div class="kpi-lbl">Mayor remontada</div>'
            f'<div class="kpi-val pos mono">+{_esc(bg.get("gain"))}</div>'
            f'<div class="muted">{_esc(bg.get("name"))} (P{_esc(bg.get("grid"))} -> P{_esc(bg.get("finish"))})</div></div>'
        )
    if stops:
        fs = stops[0]
        fs_txt = f"{float(fs.get('duration_sec') or 0):.2f} s"
        kpi_cards.append(
            f'<div class="card kpi"><div class="kpi-lbl">{_esc(pit_lbl)}</div>'
            f'<div class="kpi-val mono">{_esc(fs_txt)}</div>'
            f'<div class="muted">{_esc(fs.get("team"))} · {_esc(fs.get("code"))} (v. {_esc(fs.get("lap"))})</div></div>'
        )
    if kpi_cards:
        parts.append(f'<section class="section"><div class="grid-3">{"".join(kpi_cards)}</div></section>')

    strategies = lupa.get("strategies") or []
    total_laps = max(1, int(lupa.get("total_laps") or 1))
    if strategies:
        rows_html = []
        for st in strategies:
            segs_html = []
            for seg in st.get("stints", []):
                pct = max(2.0, (float(seg.get("laps") or 1) / total_laps) * 100.0)
                comp_es = str(seg.get("compound_es") or "—")
                lbl = f"{comp_es[0]} · {seg.get('laps')}v" if pct >= 12 else comp_es[:1]
                segs_html.append(
                    f'<div class="stint-seg" style="width:{pct:.2f}%;background:{_esc(seg.get("color"))};color:{_esc(seg.get("text_color"))}" '
                    f'title="{_esc(comp_es)}: v.{_esc(seg.get("lap_start"))}-{_esc(seg.get("lap_end"))} ({_esc(seg.get("laps"))} vueltas)">'
                    f'{_esc(lbl)}</div>'
                )
            tc = _esc(st.get("team_color", "#4B525C"))
            rows_html.append(
                f'<div class="strat-row">'
                f'<div class="strat-driver mono"><span class="muted">{_esc(_fmt_pos(st.get("position_label")))}</span> '
                f'<span class="team-dot" style="background:{tc}"></span>'
                f'<strong>{_esc(st.get("code"))}</strong></div>'
                f'<div class="strat-bar">{"".join(segs_html)}</div>'
                f'<div class="strat-stops mono muted">{_esc(st.get("stops"))} p.</div>'
                f'</div>'
            )
        legend = (
            '<div class="legend">'
            '<span><i style="background:#D92D20"></i>Blando</span>'
            '<span><i style="background:#C99300"></i>Medio</span>'
            '<span><i style="background:#4B525C"></i>Duro</span>'
            '<span><i style="background:#1B7A43"></i>Intermedio</span>'
            '<span><i style="background:#1D5FA7"></i>Lluvia</span>'
            '</div>'
        )
        parts.append(
            f'<section class="section">'
            f'<div class="sec-head"><h2 class="sec-title">Estrategia de neumáticos</h2>'
            f'<span class="muted">{len(strategies)} pilotos · {total_laps} vueltas totales</span></div>'
            f'<div class="card">{legend}{"".join(rows_html)}</div></section>'
        )

    bottom_cards = []
    if stops:
        p_rows = []
        for idx, s in enumerate(stops):
            tc = _esc(s.get("team_color", "#4B525C"))
            dur_txt = f"{float(s.get('duration_sec') or 0):.2f} s"
            p_rows.append(
                f'<tr><td class="mono">{idx + 1}</td>'
                f'<td><span class="team-dot" style="background:{tc}"></span>'
                f'<strong>{_esc(s.get("code"))}</strong> <span class="muted">{_esc(s.get("team"))}</span></td>'
                f'<td class="mono muted">v.{_esc(s.get("lap"))}</td>'
                f'<td class="mono strong num-col">{_esc(dur_txt)}</td></tr>'
            )
        bottom_cards.append(
            f'<div class="card table-wrap"><div class="subhead">{_esc(pit_lbl)}</div>'
            f'<table><thead><tr><th>#</th><th>Piloto</th><th>V.</th><th class="num-col">Tiempo</th></tr></thead>'
            f'<tbody>{"".join(p_rows)}</tbody></table></div>'
        )
    if gainers:
        g_rows = []
        for g in gainers:
            tc = _esc(g.get("team_color", "#4B525C"))
            g_rows.append(
                f'<tr><td><span class="team-dot" style="background:{tc}"></span>'
                f'<strong>{_esc(g.get("name"))}</strong></td>'
                f'<td class="mono muted">P{_esc(g.get("grid"))} -> P{_esc(g.get("finish"))}</td>'
                f'<td class="mono pos strong num-col">+{_esc(g.get("gain"))}</td></tr>'
            )
        bottom_cards.append(
            f'<div class="card table-wrap"><div class="subhead">Mayores remontadas</div>'
            f'<table><thead><tr><th>Piloto</th><th>Movimiento</th><th class="num-col">Gan.</th></tr></thead>'
            f'<tbody>{"".join(g_rows)}</tbody></table></div>'
        )
    if bottom_cards:
        parts.append(f'<section class="section"><div class="grid-2">{"".join(bottom_cards)}</div></section>')

    return "".join(parts)


def render_motor_html(event: dict[str, Any], out_path: Path) -> Path:
    theme = get_theme(str(event.get("theme") or event.get("sport") or "f1"))
    paper = theme["paper"]
    surface = theme["surface"]
    card = theme["card"]
    zone = theme["zone"]
    ink = theme["ink"]
    muted = theme["muted"]
    rule = theme["rule"]
    accent = theme["accent"]
    positive = theme["positive"]

    css = f"""
:root {{
  --paper: {paper};
  --surface: {surface};
  --card: {card};
  --zone: {zone};
  --ink: {ink};
  --muted: {muted};
  --rule: {rule};
  --accent: {accent};
  --pos: {positive};
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0;
  background: var(--paper);
  color: var(--ink);
  font-family: Inter, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  line-height: 1.48;
  -webkit-font-smoothing: antialiased;
}}
.topbar {{ height: 6px; background: var(--accent); }}
.wrap {{ max-width: 980px; margin: 0 auto; padding: 26px 20px 56px; }}
.masthead {{
  border-top: 3px solid var(--ink);
  border-bottom: 1.5px solid var(--ink);
  padding: 16px 0 14px;
  text-align: center;
}}
.kicker {{
  font-size: 12px;
  font-weight: 700;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--accent);
}}
.brand {{
  font-family: Georgia, "Times New Roman", serif;
  font-size: clamp(32px, 5vw, 48px);
  font-weight: 700;
  letter-spacing: -0.02em;
  margin: 2px 0;
  line-height: 1.05;
}}
.tagline {{ font-family: Georgia, serif; font-style: italic; color: var(--muted); font-size: 14px; }}
.block-nav {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 18px 0 22px;
  justify-content: center;
}}
.nav-tab {{
  text-decoration: none;
  color: var(--ink);
  background: var(--surface);
  border: 1px solid var(--rule);
  padding: 7px 14px;
  border-radius: 999px;
  font-size: 13px;
  font-weight: 600;
}}
.nav-tab.active {{
  background: var(--ink);
  color: var(--card);
  border-color: var(--ink);
}}
.hero {{ margin-bottom: 22px; }}
.hero-meta {{ font-size: 13px; color: var(--muted); margin-bottom: 6px; }}
.hero h1 {{
  font-family: Georgia, "Times New Roman", serif;
  font-size: clamp(26px, 4vw, 38px);
  line-height: 1.12;
  margin: 0 0 8px;
  letter-spacing: -0.015em;
}}
.hero-sub {{ margin: 0; font-size: 16px; color: var(--muted); }}
.context-box {{
  margin-top: 12px;
  background: var(--surface);
  border-left: 3px solid var(--accent);
  padding: 10px 14px;
  font-size: 14px;
  color: var(--ink);
  border-radius: 0 6px 6px 0;
}}
.section {{ margin: 26px 0; }}
.sec-head {{ display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px; margin-bottom: 10px; }}
.sec-title {{
  font-family: Georgia, serif;
  font-size: 22px;
  margin: 0 0 10px;
  letter-spacing: -0.01em;
}}
.sec-head .sec-title {{ margin: 0; }}
.subhead {{ font-size: 13px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); margin: 0 0 10px; }}
.card {{
  background: var(--card);
  border: 1px solid var(--rule);
  border-radius: 10px;
  padding: 16px;
}}
.table-wrap {{ padding: 12px 14px; overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 14px; min-width: 520px; }}
th {{
  text-align: left;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--muted);
  border-bottom: 1.5px solid var(--rule);
  padding: 6px 8px 8px;
}}
td {{ padding: 8px; border-bottom: 1px solid var(--surface); vertical-align: middle; }}
tr:last-child td {{ border-bottom: none; }}
tr.row-es td {{ background: rgba(184, 29, 36, 0.055); }}
.pos-col {{ width: 78px; font-weight: 700; white-space: nowrap; }}
.num-col, th.num-col {{ text-align: right; white-space: nowrap; }}
.mono {{ font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 13px; }}
.strong {{ font-weight: 700; }}
.muted {{ color: var(--muted); }}
.team-dot {{ display: inline-block; width: 9px; height: 9px; border-radius: 2px; margin-right: 7px; vertical-align: middle; }}
.delta {{ font-size: 11px; font-weight: 700; padding: 1px 5px; border-radius: 4px; margin-left: 4px; }}
.delta.pos, .pos {{ color: var(--pos); }}
.delta.neg {{ color: var(--accent); }}
.fl-pill, .es-pill {{
  display: inline-block;
  margin-left: 6px;
  font-size: 10px;
  font-weight: 800;
  padding: 1px 5px;
  border-radius: 4px;
  vertical-align: middle;
}}
.fl-pill {{ background: var(--ink); color: #FFFFFF; }}
.es-pill {{ background: var(--accent); color: #FFFFFF; letter-spacing: 0.04em; }}
.grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
.grid-2 table {{ min-width: 0; }}
.grid-3 {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }}

/* --- Parrilla de salida escalonada (estilo asfalto) --- */
.asphalt-track {{
  position: relative;
  background: linear-gradient(180deg, #CDD2DA 0%, #C2C8D1 100%);
  border: 1px solid #B5BCC6;
  border-radius: 14px;
  padding: 18px 20px 46px;
  overflow: hidden;
}}
.start-line {{
  display: grid;
  grid-template-columns: auto 1fr auto;
  align-items: center;
  gap: 12px;
  margin-bottom: 18px;
}}
.checkers {{
  height: 12px;
  border-radius: 2px;
  background-image:
    linear-gradient(45deg, #14161A 25%, transparent 25%),
    linear-gradient(-45deg, #14161A 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #14161A 75%),
    linear-gradient(-45deg, transparent 75%, #14161A 75%);
  background-size: 12px 12px;
  background-position: 0 0, 0 6px, 6px -6px, -6px 0;
  background-color: #FFFFFF;
  opacity: 0.88;
}}
.pole-marker, .dir-marker {{
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.1em;
  color: var(--ink);
  background: rgba(255, 255, 255, 0.72);
  padding: 3px 8px;
  border-radius: 4px;
}}
.grid-rows {{
  position: relative;
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 36px;
  row-gap: 12px;
  background: linear-gradient(
    90deg,
    transparent calc(50% - 1px),
    rgba(255, 255, 255, 0.5) calc(50% - 1px),
    rgba(255, 255, 255, 0.5) calc(50% + 1px),
    transparent calc(50% + 1px)
  );
}}
.grid-slot {{
  padding: 7px 7px 0;
  border-top: 3px solid rgba(255, 255, 255, 0.94);
  border-left: 3px solid rgba(255, 255, 255, 0.94);
  border-right: 3px solid rgba(255, 255, 255, 0.94);
  border-radius: 6px 6px 0 0;
}}
.grid-slot.even {{
  transform: translateY(26px);
}}
.slot-inner {{
  background: rgba(244, 245, 247, 0.95);
  border: 1px solid rgba(20, 22, 26, 0.1);
  border-radius: 5px;
  padding: 9px 11px;
  display: flex;
  flex-direction: column;
  gap: 3px;
}}
.grid-slot.pole .slot-inner {{
  background: #FFFFFF;
  box-shadow: 0 2px 10px rgba(20, 22, 26, 0.12);
}}
.grid-slot.is-spanish .slot-inner {{
  box-shadow: 0 0 0 2px var(--accent);
}}
.slot-top, .slot-bottom {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}}
.slot-pos {{ font-weight: 800; color: var(--ink); font-size: 13px; }}
.grid-slot.pole .slot-pos {{ color: var(--accent); }}
.slot-code {{ font-size: 11px; white-space: nowrap; }}
.slot-name {{ font-weight: 700; font-size: 15px; line-height: 1.2; color: var(--ink); }}
.slot-team {{ font-size: 12px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.slot-metric {{ font-size: 12px; font-weight: 700; color: var(--ink); white-space: nowrap; }}
.grid-tail {{
  margin-top: 44px;
  padding-top: 12px;
  border-top: 2px dashed rgba(255, 255, 255, 0.72);
}}
.tail-title {{
  font-size: 11px;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--ink);
  margin-bottom: 8px;
}}
.tail-list {{ display: flex; flex-direction: column; gap: 6px; }}
.tail-item {{
  background: rgba(244, 245, 247, 0.9);
  border-radius: 6px;
  padding: 7px 10px;
  font-size: 13px;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}}
.tail-item.is-spanish {{ box-shadow: 0 0 0 2px var(--accent); }}
.tail-status {{ margin-left: auto; font-size: 12px; }}

.podium {{ display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; align-items: end; }}
.podium-card {{
  background: var(--card);
  border: 1px solid var(--rule);
  border-radius: 10px;
  padding: 14px;
  text-align: center;
}}
.podium-card.winner {{ background: #FFFFFF; padding: 20px 14px; box-shadow: 0 2px 10px rgba(20, 22, 26, 0.06); }}
.pod-pos {{ font-size: 13px; font-weight: 800; color: var(--accent); letter-spacing: 0.08em; }}
.pod-num {{ font-size: 12px; color: var(--muted); margin-top: 4px; }}
.pod-name {{ font-family: Georgia, serif; font-size: 19px; font-weight: 700; margin: 4px 0 2px; }}
.pod-team {{ font-size: 12px; color: var(--muted); }}
.pod-time {{ margin-top: 8px; font-weight: 700; color: var(--ink); }}
.sp-card {{ display: flex; flex-direction: column; gap: 8px; }}
.sp-head {{ display: flex; align-items: center; gap: 12px; }}
.dorsal {{
  width: 44px; height: 44px; border-radius: 8px;
  background: var(--zone); color: var(--ink);
  display: grid; place-items: center;
  font-family: Georgia, serif; font-size: 20px; font-weight: 700;
  flex-shrink: 0;
}}
.sp-name {{ font-weight: 700; font-size: 16px; }}
.sp-team {{ font-size: 12px; color: var(--muted); }}
.sp-row {{ display: flex; flex-wrap: wrap; align-items: baseline; gap: 8px; font-size: 13px; border-top: 1px solid var(--surface); padding-top: 6px; }}
.sp-code {{ font-weight: 600; min-width: 110px; }}
.sp-pos {{ font-weight: 800; color: var(--accent); }}
.sp-meta {{ color: var(--muted); }}
.sp-standing {{ font-size: 13px; padding-top: 6px; border-top: 1px dashed var(--rule); }}
.duel-row {{
  background: var(--card); border: 1px solid var(--rule); border-radius: 8px;
  padding: 10px 12px; display: flex; justify-content: space-between; align-items: center; gap: 8px;
}}
.duel-team {{ font-weight: 600; font-size: 13px; }}
.duel-body {{ display: flex; gap: 8px; align-items: center; white-space: nowrap; }}
.duel-win {{ font-weight: 800; color: var(--ink); }}
.kpi-lbl {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); font-weight: 700; }}
.kpi-val {{ font-size: 24px; font-weight: 800; margin: 6px 0 2px; }}
.insights {{ margin: 0; padding-left: 18px; }}
.insights li {{ margin-bottom: 6px; }}
.legend {{ display: flex; flex-wrap: wrap; gap: 14px; font-size: 12px; color: var(--muted); margin-bottom: 12px; }}
.legend i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }}
.strat-row {{ display: grid; grid-template-columns: 104px 1fr 38px; align-items: center; gap: 10px; margin-bottom: 7px; }}
.strat-driver {{ white-space: nowrap; font-size: 12px; }}
.strat-bar {{ display: flex; height: 22px; background: var(--surface); border-radius: 4px; overflow: hidden; border: 1px solid var(--rule); }}
.stint-seg {{
  display: flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 700; border-right: 1px solid rgba(255,255,255,0.55);
  overflow: hidden; white-space: nowrap;
}}
.stint-seg:last-child {{ border-right: none; }}
.strat-stops {{ text-align: right; font-size: 12px; }}
footer {{
  margin-top: 34px; padding-top: 14px; border-top: 1px solid var(--rule);
  font-size: 12px; color: var(--muted); display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px;
}}
@media (max-width: 720px) {{
  .grid-2, .grid-3, .podium {{ grid-template-columns: 1fr; }}
  .grid-rows {{ grid-template-columns: 1fr; background: none; }}
  .grid-slot.even {{ transform: none; }}
  .asphalt-track {{ padding: 14px 12px 20px; }}
  .strat-row {{ grid-template-columns: 88px 1fr 32px; }}
}}
"""

    block = event.get("block", "")
    sessions = event.get("sessions", [])
    grid_html = ""
    if block == "sabado":
        q_sess = next((s for s in sessions if s.get("code") == "Q"), None)
        if q_sess and q_sess.get("results"):
            grid_html = _render_starting_grid(q_sess, event, mode="qualy")
    elif block == "carrera":
        r_sess = next((s for s in sessions if s.get("code") == "RACE"), None)
        if r_sess and r_sess.get("results"):
            grid_html = _render_starting_grid(r_sess, event, mode="race_grid")

    sessions_html = "".join(_render_session_table(s, event) for s in sessions)
    context_html = f'<div class="context-box">{_esc(event.get("context_note"))}</div>' if event.get("context_note") else ""
    spanish_html = _render_spanish_cards(event.get("spanish_focus", []))
    duels_html = _render_duels(
        event.get("teammate_duels", []),
        title="Duelos entre compañeros (Carrera)" if block == "lupa" else "Duelos entre compañeros",
    )
    standings_html = _render_standings(event.get("standings"))
    lupa_html = _render_lupa(event.get("lupa"), full=(block == "lupa"))

    place = " · ".join(x for x in (event.get("circuit"), event.get("locality"), event.get("country"), event.get("date_label")) if x)
    sprint_badge = " · Fin de semana Sprint" if event.get("is_sprint_weekend") else ""

    doc = f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <meta name="robots" content="noindex,nofollow" />
  <title>{_esc(event.get("headline"))} — {_esc(BRAND_NAME)}</title>
  <style>{css}</style>
</head>
<body>
  <div class="topbar"></div>
  <main class="wrap">
    <header class="masthead">
      <div class="kicker">{_esc(event.get("kicker"))}</div>
      <div class="brand">{_esc(BRAND_NAME)}</div>
      <div class="tagline">{_esc(BRAND_TAGLINE)}</div>
    </header>
    {_render_nav(event)}
    <section class="hero">
      <div class="hero-meta">{_esc(place)}{_esc(sprint_badge)}</div>
      <h1>{_esc(event.get("headline"))}</h1>
      <p class="hero-sub">{_esc(event.get("subtitle"))}</p>
      {context_html}
    </section>
    {lupa_html}
    {grid_html}
    {sessions_html}
    {spanish_html}
    {duels_html}
    {standings_html}
    <footer>
      <span>{_esc(BRAND_NAME)} · Sección {_esc(event.get("sport_label"))} · Papel asfalto {_esc(paper)}</span>
      <span>Datos: Jolpica-F1 y OpenF1 · Vista local de prueba</span>
    </footer>
  </main>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(doc, encoding="utf-8")
    return out_path
