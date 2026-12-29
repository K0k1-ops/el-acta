from __future__ import annotations

import json
from pathlib import Path

from core.config import BRAND_NAME
from core.linter_es import lint_text
from core.verify import verify_edition_integrity, verify_text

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


def _pct(val) -> str:
    try:
        f = float(val)
        return f"{int(f)}%" if f.is_integer() else f"{f:.1f}%".replace(".", ",")
    except Exception:
        return "0%"


def _pm(val) -> str:
    try:
        n = int(val)
    except Exception:
        return "0"
    if n > 0:
        return f"+{n}"
    if n < 0:
        return f"−{abs(n)}"
    return "0"


def _tight_game(games: list[dict]) -> dict | None:
    if not games:
        return None
    return min(games, key=lambda g: int(g.get("margin") or 0))


def _movers_line(rows: list[dict], label: str) -> str:
    movers = []
    for r in rows[:10]:
        d = int(r.get("rank_delta") or 0)
        if d > 0:
            movers.append(f"{r['tricode']} ▲{d}")
        elif d < 0:
            movers.append(f"{r['tricode']} ▼{abs(d)}")
    if not movers:
        return f"{label}: sin cambios."
    return f"{label}: {', '.join(movers)}."


def _tz_label(upcoming: list[dict]) -> str:
    if any("CEST" in str(u.get("tipoff_cet", "")) for u in upcoming if isinstance(u, dict)):
        return "CEST"
    if upcoming:
        return "CET"
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Z") or "CET"


def build_briefing_md(edition: dict) -> str:
    date_es = _fecha_es(edition.get("slate_date", ""))
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    ru = edition.get("runner_up")
    quinteto = edition.get("quinteto") or []
    signals = edition.get("signals") or []
    standings = edition.get("standings") or {"east": [], "west": []}
    upcoming = edition.get("upcoming_cet") or []

    lines = [
        f"# {BRAND_NAME} · NBA · {date_es}",
        "",
        f"Jornada de {len(games)} partidos disputados. Solo entran datos verificados del box score oficial.",
        "",
    ]

    if mvp:
        lines.extend([
            "## MVP de la jornada",
            f"**{mvp['name']} ({mvp['team']})** lidera la jornada entre jugadores de equipos ganadores tras el {mvp['score_line']} ante {mvp['opp']}. "
            f"Cerró con {mvp['pts']} puntos, {mvp['reb']} rebotes y {mvp['ast']} asistencias en {mvp['minutes']} min "
            f"({mvp['fg']} en campo, {_pct(mvp['fg_pct'])}; {mvp['tp']} en triples; {mvp['ft']} en libres; {_pm(mvp['plus_minus'])}).",
        ])
        if ru:
            lines.append(
                f"Se quedó cerca **{ru['name']} ({ru['team']})**: {ru['pts']} pts, {ru['reb']} reb, {ru['ast']} ast "
                f"y {_pct(ru['fg_pct'])} TC en la victoria {ru['score_line']} frente a {ru['opp']}."
            )
        lines.append("")

    if quinteto:
        lines.append("## Quinteto ideal")
        for p in quinteto:
            mark = "*" if p.get("slot_flex") else ""
            lines.append(
                f"- [{p['slot']}{mark}] {p['name']} ({p['team']}): {p['pts']} pts, {p['reb']} reb, "
                f"{p['ast']} ast · {_pct(p['fg_pct'])} TC · {_pm(p['plus_minus'])}"
            )
        lines.append("")

    if signals:
        lines.append("## Líderes de la noche")
        for s in signals:
            lines.append(f"- {s['tag']}: {s['title']} ({s['hero']} {s['hero_sub']}). {s['subtitle']}.")
        lines.append("")

    if games:
        lines.append("## Marcadores y duelos")
        for g in games:
            a_top = (g.get("away_top2") or [{}])[0]
            h_top = (g.get("home_top2") or [{}])[0]
            a_str = f"{a_top['short_name']} {a_top['pts']}/{a_top['reb']}/{a_top['ast']}" if a_top else ""
            h_str = f"{h_top['short_name']} {h_top['pts']}/{h_top['reb']}/{h_top['ast']}" if h_top else ""
            duel = f" | {a_str} vs {h_str}" if a_str and h_str else ""
            duel = duel.replace("/", "p-", 1) if False else duel  # evitar patrón X/Y de tiro
            # Formatear p/r/a sin barra para que el verificador distinga splits de líneas
            if a_top and h_top:
                duel = (
                    f" ({a_top['short_name']}: {a_top['pts']} pts, {a_top['reb']} reb, {a_top['ast']} ast · "
                    f"{h_top['short_name']}: {h_top['pts']} pts, {h_top['reb']} reb, {h_top['ast']} ast)"
                )
            lines.append(f"- {g['away']} {g['away_score']}-{g['home_score']} {g['home']}{duel}")
        lines.append("")

    lines.append("## Clasificación (Top 10)")
    east = standings.get("east") or []
    west = standings.get("west") or []
    if east:
        top3_e = ", ".join(f"{r['tricode']} {r['w']}-{r['l']}" for r in east[:3])
        lines.append(f"- Este: {top3_e}.")
    if west:
        top3_w = ", ".join(f"{r['tricode']} {r['w']}-{r['l']}" for r in west[:3])
        lines.append(f"- Oeste: {top3_w}.")
    lines.append(f"- {_movers_line(east, 'Cambios Este')}")
    lines.append(f"- {_movers_line(west, 'Cambios Oeste')}")
    lines.append("")

    lines.append(f"## Próxima madrugada ({_tz_label(upcoming)})")
    if upcoming:
        for u in upcoming[:6]:
            lines.append(f"- {u['date_es']} {u['tipoff_cet']}: {u['away']} @ {u['home']}")
        if len(upcoming) > 6:
            lines.append(f"- {len(upcoming)} partidos programados en total.")
    else:
        lines.append("- Sin partidos programados para la próxima madrugada.")

    return "\n".join(lines).strip() + "\n"


def build_telegram_txt(edition: dict) -> str:
    date_es = _fecha_es(edition.get("slate_date", ""))
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    signals = edition.get("signals") or []
    standings = edition.get("standings") or {"east": [], "west": []}
    upcoming = edition.get("upcoming_cet") or []

    lines = [
        f"{BRAND_NAME} · NBA · {date_es}",
        f"{len(games)} partidos disputados.",
        "",
    ]
    if mvp:
        lines.append(
            f"MVP ganador: {mvp['name']} ({mvp['team']}) · {mvp['pts']} pts, {mvp['reb']} reb, "
            f"{mvp['ast']} ast · {_pct(mvp['fg_pct'])} TC · 3P {mvp['tp']} · {_pm(mvp['plus_minus'])}."
        )
        lines.append("")

    if games:
        lines.append("Marcadores:")
        for g in games:
            lines.append(f"• {g['away']} {g['away_score']}-{g['home_score']} {g['home']}")
        lines.append("")

    if signals:
        lines.append("Líderes de la noche:")
        for s in signals:
            team_tag = f" ({s['team']})" if s.get("team") else ""
            lines.append(f"• {s['tag']}: {s['title']}{team_tag} · {s['hero']} {s['hero_sub']}")
        lines.append("")

    lines.append(_movers_line(standings.get("east") or [], "Este Top 10"))
    lines.append(_movers_line(standings.get("west") or [], "Oeste Top 10"))

    if upcoming:
        first = upcoming[0]
        lines.append("")
        lines.append(f"Próxima madrugada: {len(upcoming)} partidos desde {first['tipoff_cet']} ({first['away']} @ {first['home']}).")

    return "\n".join(lines).strip() + "\n"


def build_social_caption(edition: dict) -> str:
    date_es = _fecha_es(edition.get("slate_date", ""))
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    signals = edition.get("signals") or []

    lines = [f"{BRAND_NAME} · Resumen NBA del {date_es} ({len(games)} partidos)."]
    if mvp:
        lines.append(
            f"MVP ganador: {mvp['name']} ({mvp['team']}) con {mvp['pts']} pts, {mvp['reb']} reb, "
            f"{mvp['ast']} ast y {_pct(mvp['fg_pct'])} en tiro de campo ({mvp['score_line']} ante {mvp['opp']})."
        )
    scorer = next((s for s in signals if s.get("tag") == "Máx. anotador"), None)
    if scorer and mvp and scorer.get("title") != mvp.get("name"):
        lines.append(
            f"Máximo anotador de la noche: {scorer['title']} ({scorer['team']}) con {scorer['hero']} puntos."
        )
    tight = _tight_game(games)
    if tight:
        lines.append(
            f"Cierre más apretado: {tight['away']} {tight['away_score']}-{tight['home_score']} {tight['home']} "
            f"(diferencia de {tight['margin']} pts)."
        )
    lines.extend([
        "",
        f"En el carrusel: quinteto sobre media pista, 6 líderes, duelos 2 vs 2, tabla y horarios {_tz_label(edition.get('upcoming_cet') or [])}.",
        "¿Cambiarías a algún jugador del quinteto?",
        "",
        "#NBA #ElActa #Baloncesto",
    ])
    return "\n".join(lines).strip() + "\n"


def build_thread_x(edition: dict) -> str:
    date_es = _fecha_es(edition.get("slate_date", ""))
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    signals = edition.get("signals") or []
    standings = edition.get("standings") or {"east": [], "west": []}
    upcoming = edition.get("upcoming_cet") or []

    raw_posts: list[str] = []

    p1 = f"{BRAND_NAME} · NBA ({date_es}). {len(games)} partidos disputados."
    if mvp:
        p1 += (
            f"\nMVP ganador: {mvp['name']} ({mvp['team']}), {mvp['pts']} pts, {mvp['reb']} reb, "
            f"{mvp['ast']} ast, {_pct(mvp['fg_pct'])} TC, {_pm(mvp['plus_minus'])} ({mvp['score_line']} vs {mvp['opp']})."
        )
    raw_posts.append(p1)

    if games:
        score_lines = [f"{g['away']} {g['away_score']}-{g['home_score']} {g['home']}" for g in games]
        chunk = "Marcadores:"
        for sl in score_lines:
            cand = f"{chunk}\n{sl}"
            if len(cand) <= 265:
                chunk = cand
            else:
                raw_posts.append(chunk)
                chunk = f"Más marcadores:\n{sl}"
        raw_posts.append(chunk)

    if signals:
        s_lines = [f"{s['tag']}: {s['title']} ({s['hero']} {s['hero_sub']})" for s in signals]
        chunk = "Líderes de la noche:"
        for sl in s_lines:
            cand = f"{chunk}\n{sl}"
            if len(cand) <= 265:
                chunk = cand
            else:
                raw_posts.append(chunk)
                chunk = f"Líderes:\n{sl}"
        raw_posts.append(chunk)

    e_mv = _movers_line(standings.get("east") or [], "Este")
    w_mv = _movers_line(standings.get("west") or [], "Oeste")
    tail = f"Tabla Top 10\n{e_mv}\n{w_mv}"
    if upcoming:
        u0 = upcoming[0]
        extra = f"\nAgenda {_tz_label(upcoming)}: {len(upcoming)} partidos desde {u0['tipoff_cet']} ({u0['away']} @ {u0['home']})."
        if len(tail + extra) <= 265:
            tail += extra
    raw_posts.append(tail)

    total = len(raw_posts)
    numbered = [f"[{i}/{total}] {body}"[:280] for i, body in enumerate(raw_posts, 1)]
    return "\n\n".join(numbered) + "\n"


def generate_and_check_editorial(edition: dict, out_dir: Path) -> dict:
    ed_dir = out_dir / "editorial"
    ed_dir.mkdir(parents=True, exist_ok=True)

    artifacts = [
        ("briefing.md", build_briefing_md(edition), False),
        ("telegram.txt", build_telegram_txt(edition), False),
        ("social_caption.txt", build_social_caption(edition), True),
        ("thread_x.txt", build_thread_x(edition), False),
    ]

    integrity_errors = verify_edition_integrity(edition)
    verify_results = []
    lint_results = []

    for fname, content, is_social in artifacts:
        path = ed_dir / fname
        path.write_text(content, encoding="utf-8")
        verify_results.append(verify_text(content, edition, label=fname))
        lint_results.append(lint_text(content, label=fname, is_social=is_social))

    # Verificar que ningún tuit excede 280 caracteres
    thread_text = (ed_dir / "thread_x.txt").read_text(encoding="utf-8").strip()
    tweet_lengths = [len(t.strip()) for t in thread_text.split("\n\n") if t.strip()]
    max_tweet_len = max(tweet_lengths) if tweet_lengths else 0
    tweets_ok = max_tweet_len <= 280

    all_passed = (
        not integrity_errors
        and all(r["passed"] for r in verify_results)
        and all(r["passed"] for r in lint_results)
        and tweets_ok
    )

    report = {
        "slate_date": edition.get("slate_date"),
        "all_passed": all_passed,
        "integrity_errors": integrity_errors,
        "verify": verify_results,
        "linter": lint_results,
        "thread_max_chars": max_tweet_len,
        "thread_within_280": tweets_ok,
        "files": [str(ed_dir / f) for f, _, _ in artifacts],
    }
    (ed_dir / "qa_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return report
