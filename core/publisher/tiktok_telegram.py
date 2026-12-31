from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

SLOT_FILES = {
    "daily": ("reel_9x16.mp4", "Resumen diario"),
    "lupa": ("lupa_9x16.mp4", "La lupa"),
    "previa": ("previa_9x16.mp4", "La previa"),
    "historico": ("historico_9x16.mp4", "Histórico / Anomalía"),
    "balance": ("balance_9x16.mp4", "Balance semanal"),
    "mapa": ("mapa_9x16.mp4", "El Mapa NBA"),
    "oficial": ("oficial_9x16.mp4", "Traspasos / Oficial"),
    "parte": ("parte_9x16.mp4", "Parte médico"),
}

SEARCH_ROOTS = [
    Path("content/nba"),
    Path("dist"),
    Path("out"),
    Path("output"),
]

MAX_FILE_BYTES = 49 * 1024 * 1024  # margen bajo el límite de 50 MB de Telegram Bot API
MAX_TG_CAPTION_UTF16 = 1024
MAX_GROUP_SIZE = 10
DEFAULT_SITE_URL = "https://el-acta.eric-mudarra.workers.dev"


def _utf16_len(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _truncate_utf16(text: str, limit: int) -> str:
    if _utf16_len(text) <= limit:
        return text
    budget = max(0, limit - 1)
    out: list[str] = []
    used = 0
    for ch in text:
        w = _utf16_len(ch)
        if used + w > budget:
            break
        out.append(ch)
        used += w
    clipped = "".join(out)
    cut = max(clipped.rfind("\n"), clipped.rfind(" "))
    if cut > len(clipped) // 2:
        clipped = clipped[:cut]
    return clipped.rstrip() + "…"


def find_video(slot: str, target_date: str) -> Path:
    filename, _ = SLOT_FILES[slot]
    matches: list[Path] = []
    for root in SEARCH_ROOTS:
        if not root.exists():
            continue
        for p in sorted(root.rglob(filename)):
            if p.is_file() and target_date in p.as_posix():
                matches.append(p)
    if not matches:
        checked = ", ".join(str(r) for r in SEARCH_ROOTS if r.exists()) or "(ninguno)"
        raise FileNotFoundError(
            f"No se encontró {filename} para {target_date} en: {checked}"
        )
    return matches[0]


def find_carousel_files(slot: str, target_date: str) -> list[Path]:
    if slot == "daily":
        cdir = Path("content/nba") / target_date / "social" / "carousel"
    elif slot == "lupa":
        cdir = Path("content/nba") / target_date / "lupa" / "carousel"
    elif slot == "historico":
        cdir = Path("content/nba") / target_date / "historico" / "carousel"
    elif slot == "balance":
        cdir = Path("content/nba") / "_weekly" / target_date / "carousel"
    elif slot == "mapa":
        cdir = Path("content/nba") / "_mapa" / target_date / "carousel"
    elif slot == "oficial":
        cdir = Path("content/nba") / "_oficial" / target_date / "carousel"
    elif slot == "parte":
        cdir = Path("content/nba") / "_parte" / target_date / "carousel"
    else:
        cdir = Path("content/nba") / "_previews" / target_date / "carousel"

    if cdir.is_dir():
        manifest = cdir / "manifest.json"
        if manifest.is_file():
            data = json.loads(manifest.read_text(encoding="utf-8"))
            names = [str(n).strip() for n in (data.get("slides") or []) if str(n).strip()]
            files = [cdir / n for n in names if (cdir / n).is_file()]
            if files:
                return files
        files = sorted(p for p in cdir.glob("slide_*.jpg") if p.is_file())
        if files:
            return files

    raise FileNotFoundError(
        f"No se encontró carrusel 4:5 para {slot}/{target_date} en {cdir} "
        f"(ejecuta primero: python -m core.renderer.carousel_4x5 --slot {slot} --date {target_date})"
    )


def _find_text_file(directory: Path, preferred_name: str) -> Path | None:
    preferred = directory / preferred_name
    if preferred.is_file():
        return preferred
    if directory.is_dir():
        candidates = sorted(p for p in directory.glob("*.txt") if p.is_file())
        if candidates:
            return candidates[0]
    return None


def build_copy_text(slot: str, target_date: str, site_url: str) -> str:
    if not os.environ.get("PUBLIC_SITE_URL", "").strip():
        os.environ["PUBLIC_SITE_URL"] = site_url

    from core.publisher.instagram import (
        build_caption_from_daily,
        build_caption_from_lupa,
        build_caption_from_balance,
        build_caption_from_mapa,
        build_caption_from_oficial,
        build_caption_from_parte,
        build_caption_from_historico,
        build_caption_from_previa,
    )

    if slot == "daily":
        edition_path = Path("content/nba") / target_date / "edition.json"
        if edition_path.is_file():
            return build_caption_from_daily(edition_path, target_date).strip()
    elif slot == "lupa":
        lupa_txt = _find_text_file(Path("content/nba") / target_date / "lupa", "lupa.txt")
        if lupa_txt:
            return build_caption_from_lupa(lupa_txt, target_date).strip()
    elif slot == "historico":
        hist_json = Path("content/nba") / target_date / "historico" / "historico.json"
        if hist_json.is_file():
            return build_caption_from_historico(hist_json, target_date).strip()
    elif slot == "balance":
        bal_json = Path("content/nba") / "_weekly" / target_date / "balance.json"
        if bal_json.is_file():
            return build_caption_from_balance(bal_json, target_date).strip()
    elif slot == "mapa":
        mapa_json = Path("content/nba") / "_mapa" / target_date / "mapa.json"
        if mapa_json.is_file():
            return build_caption_from_mapa(mapa_json, target_date).strip()
    elif slot == "oficial":
        of_json = Path("content/nba") / "_oficial" / target_date / "oficial.json"
        if of_json.is_file():
            return build_caption_from_oficial(of_json, target_date).strip()
    elif slot == "parte":
        pm_json = Path("content/nba") / "_parte" / target_date / "parte.json"
        if pm_json.is_file():
            return build_caption_from_parte(pm_json, target_date).strip()
    elif slot == "previa":
        previa_txt = _find_text_file(
            Path("content/nba") / "_previews" / target_date, "previa.txt"
        )
        if previa_txt:
            return build_caption_from_previa(previa_txt, target_date).strip()

    _, label = SLOT_FILES[slot]
    print(f"AVISO: sin fuente de copy para {slot}/{target_date}; usando texto básico.")
    return "\n".join(
        [
            f"{label} · {target_date}",
            f"Datos y resumen: {site_url}",
            "#NBA #ElActa",
        ]
    )


def _run_tg_curl(cmd: list[str], token: str, action: str) -> None:
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        err = res.stderr.strip().replace(token, "***")
        raise RuntimeError(f"curl falló (exit {res.returncode}): {err}")
    try:
        data = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        snippet = res.stdout[:200].replace(token, "***")
        raise RuntimeError(f"Respuesta no JSON de Telegram: {snippet}") from exc
    if not data.get("ok"):
        desc = str(data.get("description", data)).replace(token, "***")
        raise RuntimeError(f"Telegram {action} error: {desc}")


def send_document(token: str, chat_id: str, file_path: Path, caption: str = "") -> None:
    size = file_path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise RuntimeError(
            f"{file_path} pesa {size / (1024 * 1024):.1f} MB (límite Telegram Bot API: 50 MB)."
        )
    url = f"https://api.telegram.org/bot{token}/sendDocument"
    cmd = [
        "curl",
        "-sS",
        "-X",
        "POST",
        url,
        "--form-string",
        f"chat_id={chat_id}",
        "--form-string",
        "disable_content_type_detection=true",
    ]
    if caption:
        cmd.extend(["--form-string", f"caption={_truncate_utf16(caption, MAX_TG_CAPTION_UTF16)}"])
    cmd.extend(["-F", f"document=@{file_path};filename={file_path.name}"])
    _run_tg_curl(cmd, token, "sendDocument")


def send_media_group_documents(
    token: str, chat_id: str, file_paths: list[Path], caption: str = ""
) -> None:
    for p in file_paths:
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            raise RuntimeError(
                f"{p} pesa {size / (1024 * 1024):.1f} MB (límite Telegram Bot API: 50 MB)."
            )

    batches = [file_paths[i : i + MAX_GROUP_SIZE] for i in range(0, len(file_paths), MAX_GROUP_SIZE)]
    url = f"https://api.telegram.org/bot{token}/sendMediaGroup"

    for b_idx, batch in enumerate(batches):
        is_last_batch = b_idx == len(batches) - 1
        if len(batch) == 1:
            send_document(token, chat_id, batch[0], caption if is_last_batch else "")
            continue
        media_items: list[dict[str, object]] = []
        cmd = [
            "curl",
            "-sS",
            "-X",
            "POST",
            url,
            "--form-string",
            f"chat_id={chat_id}",
        ]
        for i, p in enumerate(batch):
            item: dict[str, object] = {
                "type": "document",
                "media": f"attach://file{i}",
                "disable_content_type_detection": True,
            }
            if is_last_batch and i == len(batch) - 1 and caption:
                item["caption"] = caption
            media_items.append(item)
            cmd.extend(["-F", f"file{i}=@{p};filename={p.name}"])
        cmd.extend(["--form-string", f"media={json.dumps(media_items, ensure_ascii=False)}"])
        _run_tg_curl(cmd, token, "sendMediaGroup")


def send_text(token: str, chat_id: str, text: str) -> None:
    import time
    import urllib.error

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode(
        {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": "true",
        }
    ).encode("utf-8")
    last_exc = None
    data = None
    for attempt in range(1, 4):
        req = urllib.request.Request(url, data=payload, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise RuntimeError(
                    f"Telegram sendMessage fallo: {str(exc).replace(token, '***')}"
                ) from exc
            time.sleep(2 * attempt)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt == 3:
                raise RuntimeError(
                    f"Telegram sendMessage fallo: {str(exc).replace(token, '***')}"
                ) from exc
            time.sleep(2 * attempt)
        except Exception as exc:
            raise RuntimeError(
                f"Telegram sendMessage fallo: {str(exc).replace(token, '***')}"
            ) from exc
    if data is None:
        raise RuntimeError(
            f"Telegram sendMessage fallo: {str(last_exc).replace(token, '***')}"
        )
    if not data.get("ok"):
        desc = str(data.get("description", data)).replace(token, "***")
        raise RuntimeError(f"Telegram sendMessage error: {desc}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--slot", required=True, choices=sorted(SLOT_FILES))
    parser.add_argument("--date", required=True)
    parser.add_argument("--mode", choices=("carousel", "video"), default="carousel")
    parser.add_argument("--caption-file", default="")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    site_url = (
        os.environ.get("PUBLIC_SITE_URL", "").strip()
        or os.environ.get("SITE_URL", "").strip()
        or DEFAULT_SITE_URL
    )

    if args.caption_file and Path(args.caption_file).is_file():
        copy_text = Path(args.caption_file).read_text(encoding="utf-8").strip()
    else:
        copy_text = build_copy_text(args.slot, args.date, site_url)

    caption_len = _utf16_len(copy_text)
    needs_extra_msg = caption_len > MAX_TG_CAPTION_UTF16

    if args.mode == "carousel":
        files = find_carousel_files(args.slot, args.date)
        total_kb = sum(p.stat().st_size for p in files) // 1024
        if args.dry_run:
            print(f"DRY-RUN modo=carousel · {len(files)} láminas ({total_kb} KB):")
            for p in files:
                print(f"  - {p} ({p.stat().st_size // 1024} KB)")
            print(
                f"DRY-RUN longitud UTF-16: {caption_len} "
                f"({'álbum + mensaje aparte (>1024)' if needs_extra_msg else 'en el mismo envío'})"
            )
            print("--- CAPTION ---")
            print(copy_text)
            return 0

        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()
        if not token or not chat_id:
            raise SystemExit("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID.")

        inline_caption = "" if needs_extra_msg else copy_text
        if len(files) == 1:
            send_document(token, chat_id, files[0], inline_caption)
        else:
            send_media_group_documents(token, chat_id, files, inline_caption)
        if needs_extra_msg:
            send_text(token, chat_id, copy_text)
            print(
                f"OK: enviadas {len(files)} láminas como documentos + copy completo aparte "
                f"({caption_len} UTF-16 > {MAX_TG_CAPTION_UTF16})."
            )
        else:
            print(
                f"OK: enviadas {len(files)} láminas ({total_kb} KB) con descripción completa "
                f"({caption_len} UTF-16)."
            )
        return 0

    # --- Respaldo mode=video ---
    video_path = find_video(args.slot, args.date)
    if args.dry_run:
        print(f"DRY-RUN modo=video · archivo: {video_path} ({video_path.stat().st_size} bytes)")
        print(
            f"DRY-RUN longitud UTF-16: {caption_len} "
            f"({'2 mensajes: supera 1024' if needs_extra_msg else '1 solo mensaje'})"
        )
        print("--- CAPTION ---")
        print(copy_text)
        return 0

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_TIKTOK_CHAT_ID", "").strip()
    if not token or not chat_id:
        raise SystemExit("ERROR: faltan TELEGRAM_BOT_TOKEN o TELEGRAM_TIKTOK_CHAT_ID.")

    send_document(token, chat_id, video_path, "" if needs_extra_msg else copy_text)
    if needs_extra_msg:
        send_text(token, chat_id, copy_text)
        print(
            f"OK: enviado documento {video_path} + copy completo aparte "
            f"({caption_len} UTF-16 > {MAX_TG_CAPTION_UTF16})."
        )
    else:
        print(
            f"OK: enviado documento {video_path} ({video_path.stat().st_size} bytes) "
            f"con descripción completa ({caption_len} UTF-16)."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
