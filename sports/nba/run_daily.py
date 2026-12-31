from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from core.config import CONTENT_DIR, PHOTO_MODE, TIMEZONE_ES
from core.renderer.briefing_html import render_nba_edition
from core.renderer.carousel_png import render_carousel
from sports.nba.editorial import generate_and_check_editorial
from sports.nba.espanoles import build_spanish_report
from sports.nba.fetch_media import ensure_nba_headshots, ensure_photos_for_players
from sports.nba.ingest import (
    compute_standings,
    fetch_boxscore,
    fetch_schedule,
    get_games_for_date,
    get_target_slate_date,
    get_upcoming_games_cet,
)
from sports.nba.metrics import (
    build_signals,
    detect_anomalies,
    extract_games_and_performances,
    pick_mvp_and_quinteto,
    resolve_positions,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="El Acta — Generador diario NBA (Bloque 1 + 2)")
    parser.add_argument("--date", help="Fecha NBA YYYY-MM-DD (por defecto: jornada de anoche)")
    parser.add_argument("--no-media", action="store_true", help="No descargar imágenes nuevas")
    parser.add_argument("--no-social", action="store_true", help="No generar carrusel PNG 4:5")
    args = parser.parse_args()

    target = get_target_slate_date(args.date)
    print(f"=== El Acta · NBA · Jornada {target.isoformat()} ===")

    schedule, source_mode = fetch_schedule()
    raw_games = get_games_for_date(schedule, target)
    if not raw_games:
        print(f"[INFO] No hubo partidos NBA en {target.isoformat()}.")
        return 0

    completed = [g for g in raw_games if g.get("gameStatus") == 3]
    incomplete = len(raw_games) - len(completed)
    print(f"Partidos encontrados: {len(raw_games)} | Finalizados: {len(completed)} | En curso/pendientes: {incomplete}")

    boxscores = []
    for g in completed:
        gid = str(g.get("gameId", ""))
        bx = fetch_boxscore(gid)
        if bx:
            boxscores.append(bx)

    if not boxscores:
        print("[ERROR] No se pudieron descargar boxscores finalizados.")
        return 1

    games_summary, performances = extract_games_and_performances(boxscores)
    resolve_positions(performances)
    awards = pick_mvp_and_quinteto(performances)
    standings = compute_standings(schedule, slate_date=target)
    signals = build_signals(games_summary, performances)
    anomalies = detect_anomalies(games_summary, performances)
    upcoming = get_upcoming_games_cet(schedule, target)
    spanish = build_spanish_report(boxscores, games_summary, target.isoformat())

    if not args.no_media and PHOTO_MODE != "dorsal":
        print(f"\n--- RETRATOS ({PHOTO_MODE}) ---")
        featured: list[dict] = []
        if awards["mvp"]:
            featured.append(awards["mvp"])
        if awards["runner_up"]:
            featured.append(awards["runner_up"])
        featured.extend(awards["quinteto"])
        for g in games_summary:
            for p_it in g.get("away_top2", []):
                featured.append({**p_it, "team": p_it.get("team") or g.get("away", "")} if isinstance(p_it, dict) else p_it)
            for p_it in g.get("home_top2", []):
                featured.append({**p_it, "team": p_it.get("team") or g.get("home", "")} if isinstance(p_it, dict) else p_it)
        for s in signals:
            if s.get("type") == "player_stat":
                featured.append({
                    "person_id": s.get("person_id"),
                    "name": s.get("title"),
                    "team": s.get("team", ""),
                })
        for sp in spanish.get("players", []):
            featured.append({
                "person_id": sp.get("person_id"),
                "name": sp.get("name"),
                "team": sp.get("team", ""),
                "jersey": sp.get("jersey", ""),
            })
        try:
            if PHOTO_MODE == "dorsal":
                fstats = {"skipped": len(featured)}
            else:
                fstats = ensure_nba_headshots(featured)
            print(f"  Resumen imágenes (biblioteca fija): {fstats}")
        except Exception as exc:
            print(f"  [AVISO] Fallo descargando imágenes ({exc}); continúo con dorsal.")

    edition = {
        "brand": "El Acta",
        "sport": "nba",
        "slate_date": target.isoformat(),
        "generated_at_cet": datetime.now(ZoneInfo(TIMEZONE_ES)).isoformat(),
        "source_mode": source_mode,
        "incomplete_games": incomplete,
        "games": games_summary,
        "mvp": awards["mvp"],
        "runner_up": awards["runner_up"],
        "quinteto": awards["quinteto"],
        "signals": signals,
        "anomalies": anomalies,
        "standings": standings,
        "upcoming_cet": upcoming,
        "top_performances": performances[:15],
        "spanish": spanish,
    }

    out_dir = CONTENT_DIR / "nba" / target.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "edition.json"
    json_path.write_text(json.dumps(edition, ensure_ascii=False, indent=2), encoding="utf-8")
    html_path = render_nba_edition(edition, out_dir)

    print(f"\n--- ESPAÑOLES NBA ---\n  {spanish['headline']} ({spanish['summary_line']})")

    # Bloque 2: Textos editoriales + verificador numérico + linter anti-IA
    qa = generate_and_check_editorial(edition, out_dir)
    print("\n--- QA EDITORIAL (VERIFICADOR + LINTER) ---")
    for vr, lr in zip(qa["verify"], qa["linter"]):
        v_ok = "PASS" if vr["passed"] else "FAIL"
        l_ok = "PASS" if lr["passed"] else "FAIL"
        print(f"  • {vr['label']}: verify={v_ok} ({vr['checked_tokens']} cifras) | linter={l_ok} ({lr['score']}/100)")
        for err in vr["errors"]:
            print(f"      VERIFY ERROR: {err}")
        for err in lr["errors"]:
            print(f"      LINTER ERROR: {err}")
        for w in lr["warnings"]:
            print(f"      LINTER AVISO: {w}")
    print(f"  • Hilo X máx. longitud: {qa['thread_max_chars']}/280 chars ({'OK' if qa['thread_within_280'] else 'EXCEDE'})")

    # Bloque 2: Carrusel 4:5 (1080x1350 PNG)
    social_paths = []
    if not args.no_social:
        social_paths = render_carousel(edition, out_dir)
        print(f"\n--- CARRUSEL 4:5 ({len(social_paths)} PNGs) ---")
        for sp in social_paths:
            print(f"  • {sp.name} ({sp.stat().st_size // 1024} KB)")
        print(f"  OK GALERIA: {out_dir / 'social' / 'index.html'}")

    latest_link = CONTENT_DIR / "nba" / "ultima"
    try:
        should_update = (
            args.date is None
            or not latest_link.exists()
            or (latest_link.is_symlink() and target.isoformat() >= latest_link.resolve().name)
        )
        if should_update:
            if latest_link.is_symlink():
                latest_link.unlink()
            if not latest_link.exists():
                latest_link.symlink_to(target.isoformat())
    except Exception as exc:
        print(f"[AVISO] No se pudo actualizar enlace ultima: {exc}")

    print(f"\nOK JSON: {json_path}")
    print(f"OK HTML: {html_path}")
    print(f"OK EDITORIAL: {out_dir / 'editorial'}")
    print(f"OK ULTIMA: {latest_link / 'index.html'}")

    if not qa["all_passed"]:
        print("\n[ERROR] La revisión automática de calidad falló. Revisa qa_report.json.")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
