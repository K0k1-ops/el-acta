from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

from core.config import CONTENT_DIR, PHOTO_MODE, ROOT
from core.env import load_env
from core.publisher.site_builder import build_site, list_nba_editions
from core.publisher.state import mark_deployed
from core.publisher.telegram import check_qa_gate, send_edition_to_telegram, verify_bot


def _resolve_wrangler_cmd() -> list[str] | None:
    if shutil.which("wrangler"):
        return ["wrangler"]
    if shutil.which("npx"):
        return ["npx", "--yes", "wrangler"]
    return None


def _deploy_cloudflare(
    dist_dir: Path,
    backend: str,
    project_name: str,
    dry_run: bool,
) -> int:
    wrangler = _resolve_wrangler_cmd()
    if backend == "cloudflare_pages":
        cmd = (wrangler or ["npx", "--yes", "wrangler"]) + [
            "pages", "deploy", str(dist_dir),
            "--project-name", project_name,
            "--branch", "main",
        ]
    elif backend == "cloudflare_workers":
        cfg_path = ROOT / "wrangler.jsonc"
        if not cfg_path.exists():
            cfg = {
                "name": project_name,
                "compatibility_date": date.today().isoformat(),
                "assets": {"directory": "./dist"},
            }
            if dry_run:
                print(f"  [DRY-RUN] Crearía {cfg_path.name} con assets=./dist")
            else:
                cfg_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
                print(f"  OK creado {cfg_path}")
        cmd = (wrangler or ["npx", "--yes", "wrangler"]) + ["deploy"]
    else:
        raise RuntimeError(f"DEPLOY_BACKEND no soportado: {backend}")

    if dry_run:
        found = "encontrado" if wrangler else "NO instalado (se requiere Node.js / wrangler)"
        print(f"  [DRY-RUN] Wrangler: {found}")
        print(f"  [DRY-RUN] Comando previsto: {' '.join(cmd)}")
        return 0

    if not wrangler:
        raise RuntimeError(
            "No se encontró 'wrangler' ni 'npx'. Instala Node.js (o sube dist/ manualmente desde el panel de Cloudflare)."
        )

    print(f"  Ejecutando: {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=str(ROOT), check=False)
    return res.returncode


def main() -> int:
    load_env()

    parser = argparse.ArgumentParser(description="El Acta — Publicador Bloque 3 (Telegram + Cloudflare)")
    parser.add_argument("--date", help="Fecha NBA YYYY-MM-DD (por defecto: última edición)")
    parser.add_argument("--build-site", action="store_true", help="Compilar carpeta estática dist/")
    parser.add_argument("--telegram", action="store_true", help="Enviar edición y carrusel 4:5 a Telegram")
    parser.add_argument("--check-telegram", action="store_true", help="Validar TELEGRAM_BOT_TOKEN con getMe")
    parser.add_argument(
        "--deploy",
        choices=["none", "cloudflare_pages", "cloudflare_workers"],
        default="",
        help="Desplegar dist/ en Cloudflare (por defecto lee DEPLOY_BACKEND de .env)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Simular sin enviar ni subir nada")
    parser.add_argument("--force", action="store_true", help="Reenviar aunque ya figure en state/published.json")
    parser.add_argument(
        "--allow-nba-headshots",
        action="store_true",
        help="Permitir despliegue web aunque PHOTO_MODE=nba_headshot (solo pruebas privadas)",
    )
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    send_carousel = os.environ.get("TELEGRAM_SEND_CAROUSEL", "1").strip() != "0"
    public_url = os.environ.get("PUBLIC_SITE_URL", "").strip()
    project_name = os.environ.get("CLOUDFLARE_PROJECT_NAME", "el-acta").strip() or "el-acta"
    deploy_backend = (args.deploy or os.environ.get("DEPLOY_BACKEND", "none")).strip().lower()

    if args.check_telegram:
        if not token:
            print("[ERROR] Falta TELEGRAM_BOT_TOKEN en .env.")
            return 1
        try:
            me = verify_bot(token)
            print(f"OK BOT Telegram: @{me.get('username')} ({me.get('first_name')})")
        except Exception as exc:
            print(f"[ERROR] {exc}")
            return 1
        if not (args.build_site or args.telegram or deploy_backend not in ("", "none")):
            return 0

    editions = list_nba_editions(CONTENT_DIR / "nba")
    if not editions:
        print("[ERROR] No hay ediciones NBA compiladas en content/nba/.")
        return 1

    if args.date:
        target_dir = CONTENT_DIR / "nba" / args.date
        if not (target_dir / "edition.json").exists():
            print(f"[ERROR] No existe la edición {args.date} en {target_dir}.")
            return 1
        target_date = args.date
    else:
        target_date, target_dir = editions[0]

    print(f"=== El Acta · Publicador Bloque 3 · Jornada {target_date} ===")

    # Validar puerta QA antes de acciones de publicación
    if args.telegram or deploy_backend not in ("", "none"):
        try:
            check_qa_gate(target_dir)
            print("  QA gate: PASS")
        except Exception as exc:
            print(f"[BLOQUEADO] {exc}")
            return 2

    # 1. Compilar sitio estático dist/
    dist_info = None
    if args.build_site or deploy_backend not in ("", "none"):
        print("\n--- SITIO ESTÁTICO (dist/) ---")
        dist_info = build_site()
        print(
            f"  OK dist/: {dist_info['editions_count']} edición(es) | "
            f"ultima={dist_info['latest_date']} | {dist_info['total_mb']} MB | "
            f"noindex={'sí' if dist_info['noindex'] else 'no'}"
        )

    # 2. Enviar a Telegram
    if args.telegram:
        print("\n--- TELEGRAM ---")
        try:
            res = send_edition_to_telegram(
                edition_dir=target_dir,
                token=token,
                chat_id=chat_id,
                send_carousel=send_carousel,
                public_url=public_url,
                dry_run=args.dry_run,
                force=args.force,
            )
            st = res["status"]
            if st == "dry_run":
                print(
                    f"  [DRY-RUN] Destino: {res['chat_masked']} | "
                    f"PNGs: {len(res['slides'])} ({res['total_kb']} KB, {res['album_batches']} álbum(es)) | "
                    f"Texto: {res['text_chars']} chars | "
                    f"Pie en álbum: {'sí' if res['caption_in_album'] else 'no (mensaje aparte)'} | "
                    f"Botones: {' · '.join(res['buttons']) if res.get('buttons') else 'ninguno (falta PUBLIC_SITE_URL)'}"
                )
            elif st == "skipped_duplicate":
                print(f"  [OMITIDO] {target_date} ya fue enviado a {res['chat_masked']} (usa --force para repetir).")
            else:
                print(
                    f"  OK enviado ({res['mode']}) a {res['chat_masked']} | "
                    f"PNGs: {len(res['slides'])} | texto: {res['text_chars']} chars"
                )
        except Exception as exc:
            print(f"[ERROR TELEGRAM] {exc}")
            return 1

    # 3. Desplegar en Cloudflare
    if deploy_backend not in ("", "none"):
        print(f"\n--- CLOUDFLARE ({deploy_backend}) ---")
        if not args.dry_run and PHOTO_MODE == "nba_headshot" and not args.allow_nba_headshots:
            print(
                "[BLOQUEADO] PHOTO_MODE='nba_headshot' (imágenes oficiales NBA sin licencia libre).\n"
                "  Para publicar en abierto: cambia PHOTO_MODE a 'wikimedia' o 'dorsal' en core/config.py y regenera.\n"
                "  Solo para pruebas privadas: añade --allow-nba-headshots."
            )
            return 2
        try:
            rc = _deploy_cloudflare(ROOT / "dist", deploy_backend, project_name, dry_run=args.dry_run)
            if rc != 0:
                print(f"[ERROR CLOUDFLARE] El comando terminó con código {rc}.")
                return 1
            if not args.dry_run:
                mark_deployed(target_date, deploy_backend, project_name)
                print(f"  OK desplegado ({project_name}) y registrado en state/published.json")
        except Exception as exc:
            print(f"[ERROR CLOUDFLARE] {exc}")
            return 1

    if not (args.build_site or args.telegram or deploy_backend not in ("", "none")):
        print("Nada solicitado. Usa --build-site, --telegram, --check-telegram o --deploy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
