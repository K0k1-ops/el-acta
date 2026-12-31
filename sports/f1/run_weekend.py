from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from core.config import CONTENT_DIR
from core.publisher.f1_state import (
    DEFAULT_F1_LEDGER_PATH,
    compute_payload_hash,
    get_block_record,
    mark_block_generated,
    mark_block_revision,
)
from core.renderer.motor_carousel_4x5 import render_motor_carousel
from core.renderer.motor_html import render_motor_html
from core.renderer.motor_reel_mp4 import render_motor_reel_mp4
from sports.f1.editorial import build_weekend_blocks
from sports.f1.ingest import fetch_raw_weekend, find_active_gp, load_calendar

VALID_BLOCKS = ("viernes", "sabado", "carrera", "lupa")
MIN_SESSION_RESULTS = 10


def check_block_readiness(block: str, event: dict[str, Any]) -> tuple[bool, str]:
    is_sprint = bool(event.get("is_sprint_weekend"))
    sess_counts: dict[str, int] = {}
    for s in event.get("sessions") or []:
        code = str(s.get("code") or "").upper()
        sess_counts[code] = len(s.get("results") or [])

    if block == "viernes":
        req = ("FP1", "SQ") if is_sprint else ("FP1", "FP2")
        missing = [c for c in req if sess_counts.get(c, 0) < MIN_SESSION_RESULTS]
        if missing:
            return False, f"sesiones incompletas {missing} ({sess_counts})"
        return True, "ok"

    if block == "sabado":
        req = ("SPR", "Q") if is_sprint else ("Q",)
        missing = [c for c in req if sess_counts.get(c, 0) < MIN_SESSION_RESULTS]
        if missing:
            return False, f"sesiones incompletas {missing} ({sess_counts})"
        return True, "ok"

    if block == "carrera":
        if sess_counts.get("RACE", 0) < MIN_SESSION_RESULTS:
            return False, f"RACE insuficiente ({sess_counts.get('RACE', 0)} pilotos)"
        st = event.get("standings") or {}
        n_drv = len(st.get("drivers") or [])
        n_con = len(st.get("constructors") or [])
        if n_drv < MIN_SESSION_RESULTS or n_con < 5:
            return False, f"clasificación Mundial pendiente (pilotos={n_drv}, equipos={n_con})"
        return True, "ok"

    if block == "lupa":
        lp = event.get("lupa") or {}
        laps = int(lp.get("total_laps") or 0)
        strats = len(lp.get("strategies") or [])
        stops = len(lp.get("fastest_stops") or [])
        insights = len(lp.get("insights") or [])
        if laps <= 0 or strats < 5 or stops < 1 or insights < 1:
            return False, f"datos incompletos (laps={laps}, strats={strats}, stops={stops}, insights={insights})"
        return True, "ok"

    return False, f"bloque desconocido: {block}"


def _write_github_output(path_str: str, values: dict[str, str]) -> None:
    if not path_str:
        return
    p = Path(path_str)
    with p.open("a", encoding="utf-8") as fh:
        for k, v in values.items():
            fh.write(f"{k}={v}\n")


def _write_block(out_root: Path, block: str, event: dict[str, Any], render_media: bool = False) -> tuple[Path, int, bool]:
    b_dir = out_root / block
    b_dir.mkdir(parents=True, exist_ok=True)
    (b_dir / "event.json").write_text(
        json.dumps(event, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    html_path = render_motor_html(event, b_dir / "index.html")
    n_slides = 0
    reel_ok = False
    if render_media:
        manifest = render_motor_carousel(event, b_dir / "carousel")
        n_slides = len(manifest.get("slides", []))
        reel_ok = render_motor_reel_mp4(event, b_dir / "reel.mp4")
    return html_path, n_slides, reel_ok


def main() -> int:
    parser = argparse.ArgumentParser(description="Generador F1 para El Acta (auto / replay)")
    parser.add_argument("--mode", choices=("auto", "replay"), default="auto")
    parser.add_argument("--season", type=int, default=datetime.now(timezone.utc).year)
    parser.add_argument("--round", type=int, default=None, help="Ronda explícita para replay")
    parser.add_argument("--blocks", default="viernes,sabado,carrera,lupa", help="Bloques separados por coma")
    parser.add_argument("--date", default="", help="Fecha simulada YYYY-MM-DD para --mode auto")
    parser.add_argument("--no-cache", action="store_true", help="Forzar descarga fresca")
    parser.add_argument("--media", action="store_true", help="Generar también carrusel 4:5 y reel 9:16")
    parser.add_argument("--dry-run", action="store_true", help="Evaluar y planificar sin escribir archivos ni estado")
    parser.add_argument("--force", action="store_true", help="Regenerar aunque el hash coincida o ya esté publicado")
    parser.add_argument("--write-state", action="store_true", help="Actualizar state/f1_published.json también en replay")
    parser.add_argument("--state-path", default="", help="Ruta alternativa opcional de ledger F1")
    parser.add_argument("--github-output", default="", help="Archivo GITHUB_OUTPUT opcional")
    args = parser.parse_args()

    use_cache = not args.no_cache
    state_path = Path(args.state_path) if args.state_path else DEFAULT_F1_LEDGER_PATH
    update_state = (not args.dry_run) and (args.mode == "auto" or args.write_state)
    wanted = [b.strip().lower() for b in args.blocks.split(",") if b.strip()]
    invalid = [b for b in wanted if b not in VALID_BLOCKS]
    if invalid:
        print(f"[ERROR] Bloques no válidos: {invalid}. Válidos: {VALID_BLOCKS}")
        return 2

    if args.date:
        try:
            today = date.fromisoformat(args.date)
        except ValueError:
            print(f"[ERROR] Fecha inválida en --date: {args.date!r} (usa YYYY-MM-DD).")
            return 2
    else:
        today = datetime.now(timezone.utc).date()

    if args.mode == "auto":
        races = load_calendar(args.season, use_cache=use_cache)
        if not races:
            print(f"SKIP: sin calendario disponible para {args.season}")
            _write_github_output(args.github_output, {"f1_changed": "false", "f1_gp_slug": "", "f1_deploy_blocks": ""})
            return 0
        active = find_active_gp(races, today_utc=today)
        if not active:
            print(f"SKIP: sin Gran Premio activo hoy ({today.isoformat()}) en temporada {args.season}")
            _write_github_output(args.github_output, {"f1_changed": "false", "f1_gp_slug": "", "f1_deploy_blocks": ""})
            return 0
        round_num = int(active["round"])
        print(f"[AUTO] GP activo ({today.isoformat()}): R{round_num:02d} {active.get('raceName')}")
    else:
        if args.round is None:
            print("[ERROR] En --mode replay debes indicar --round <N>.")
            return 2
        round_num = int(args.round)

    raw = fetch_raw_weekend(args.season, round_num, use_cache=use_cache)
    blocks = build_weekend_blocks(raw)
    gp_slug = raw["gp_slug"]
    out_root = CONTENT_DIR / "f1" / str(args.season) / gp_slug

    tag = "[DRY-RUN] " if args.dry_run else ""
    print(f"{tag}[OK] Evaluando {gp_slug} ({'SPRINT' if raw['is_sprint'] else 'NORMAL'}) -> {out_root}")

    generated_blocks: list[str] = []
    pending_deploy_blocks: list[str] = []
    planned_blocks: list[str] = []

    for b in wanted:
        ev = blocks[b]
        ready, reason = check_block_readiness(b, ev)
        n_sess = ", ".join(f"{s['code']}={len(s['results'])}" for s in ev.get("sessions", []))
        extra = ""
        if b == "lupa" and ev.get("lupa"):
            lp = ev["lupa"]
            extra = f" | stints={len(lp.get('strategies', []))} paradas={len(lp.get('fastest_stops', []))}"

        if args.mode == "auto" and not ready:
            print(f"  - {b:8s} -> SKIP_NOT_READY ({reason})")
            continue
        if args.mode == "replay" and not ready:
            print(f"  - {b:8s} -> [AVISO] datos incompletos ({reason})")

        p_hash = compute_payload_hash(ev)
        rec = get_block_record(args.season, gp_slug, b, path=state_path) if (args.mode == "auto" or args.write_state) else None

        if rec and not args.force:
            web_ok = (rec.get("channels") or {}).get("web", {}).get("status") == "ok"
            same_hash = rec.get("payload_hash") == p_hash
            files_exist = (out_root / b / "event.json").is_file() and (out_root / b / "index.html").is_file()

            if same_hash and web_ok:
                print(f"  - {b:8s} -> SKIP_UNCHANGED (publicado, hash igual)")
                continue
            if same_hash and files_exist and not web_ok and rec.get("status") == "generated":
                print(f"  - {b:8s} -> PENDING_DEPLOY (ya generado, web aún pendiente)")
                pending_deploy_blocks.append(b)
                continue
            if (not same_hash) and rec.get("status") == "published":
                if update_state:
                    mark_block_revision(args.season, gp_slug, b, p_hash, path=state_path)
                print(f"  - {b:8s} -> REVISION_AVAILABLE (hash distinto al publicado; usa --force para regenerar)")
                continue

        if args.dry_run:
            print(f"  - {b:8s} -> [DRY-RUN] GENERATE ({n_sess or 'análisis'}{extra} | hash={p_hash[:18]}...)")
            planned_blocks.append(b)
            continue

        html_path, n_slides, reel_ok = _write_block(out_root, b, ev, render_media=args.media)
        out_rel = str(html_path.parent.relative_to(CONTENT_DIR.parent))
        if update_state:
            mark_block_generated(
                args.season,
                gp_slug,
                b,
                payload_hash=p_hash,
                out_rel=out_rel,
                has_carousel=(n_slides > 0),
                has_reel=reel_ok,
                path=state_path,
            )
        generated_blocks.append(b)
        media_info = f" | carousel={n_slides} reel={'OK' if reel_ok else 'omitido'}" if args.media else ""
        print(f"  - {b:8s} -> {html_path.relative_to(CONTENT_DIR.parent)} ({n_sess or 'análisis'}{extra}{media_info})")

    deploy_blocks = generated_blocks + [b for b in pending_deploy_blocks if b not in generated_blocks]
    changed = bool(deploy_blocks)
    if args.dry_run:
        print(f"[DRY-RUN] Resumen: {len(planned_blocks)} por generar, {len(pending_deploy_blocks)} pendientes de deploy.")
    elif args.mode == "auto" and not changed:
        print(f"SKIP: sin cambios nuevos en {gp_slug}.")

    _write_github_output(
        args.github_output,
        {
            "f1_changed": "true" if changed else "false",
            "f1_gp_slug": gp_slug,
            "f1_round": str(round_num),
            "f1_deploy_blocks": ",".join(deploy_blocks),
            "f1_run_tag": f"{args.season}-{gp_slug}",
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
