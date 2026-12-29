from __future__ import annotations

import argparse
import os

import requests

from core.env import load_env

TG_API_BASE = "https://api.telegram.org/bot{token}/{method}"


def _sanitize(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


def main() -> int:
    load_env()
    parser = argparse.ArgumentParser(description="Enviar alerta de fallo de workflow a Telegram sin filtrar secretos.")
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--date", default="")
    parser.add_argument("--mode", default="")
    parser.add_argument("--reason", default="Revisar logs del workflow en GitHub Actions.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com").strip().rstrip("/")
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    run_id = os.environ.get("GITHUB_RUN_ID", "").strip()
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if (repo and run_id) else ""

    lines = [
        f"EL ACTA · ALERTA DE FALLO ({args.workflow})",
    ]
    if args.date:
        lines.append(f"Fecha: {args.date}" + (f" · Modo: {args.mode}" if args.mode else ""))
    elif args.mode:
        lines.append(f"Modo: {args.mode}")
    lines.append(f"Detalle: {args.reason}")
    if run_url:
        lines.append(f"Logs: {run_url}")
    text = "\n".join(lines)

    if args.dry_run:
        print("[DRY-RUN] Alerta que se enviaría:")
        print(text)
        return 0

    if not token or not chat_id:
        print("[AVISO] Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID; no se envía alerta.")
        return 0

    try:
        r = requests.post(
            TG_API_BASE.format(token=token, method="sendMessage"),
            json={
                "chat_id": str(chat_id),
                "text": text[:4000],
                "disable_web_page_preview": True,
            },
            timeout=20,
        )
        body = r.json() if r.headers.get("Content-Type", "").startswith("application/json") else {}
        if r.status_code != 200 or not body.get("ok"):
            desc = body.get("description") or f"HTTP {r.status_code}"
            print(f"[AVISO] Telegram rechazó alerta: {_sanitize(str(desc), token)}")
        else:
            print("OK alerta de fallo enviada a Telegram.")
    except requests.RequestException as exc:
        print(f"[AVISO] Error de red enviando alerta: {_sanitize(str(exc), token)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
