from __future__ import annotations
from pathlib import Path

import html
import json
import re
import time
import unicodedata
from datetime import date

import requests

from core.config import NBA_CREDITS_PATH, NBA_HEADSHOTS_DIR, NBA_MEDIA_DIR

NBA_HEADSHOT_URLS = [
    "https://cdn.nba.com/headshots/nba/latest/1040x760/{person_id}.png",
    "https://cdn.nba.com/headshots/nba/latest/260x190/{person_id}.png",
]
NBA_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
    "Referer": "https://www.nba.com/",
}

WIKI_API = "https://en.wikipedia.org/w/api.php"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
WIKI_HEADERS = {
    "User-Agent": "ElActaNBA/0.2 (https://github.com/K0k1-ops/el-acta; editorial basketball tool)"
}
ALLOWED_MIMES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MISS_RETRY_DAYS = 14


def ensure_nba_headshots(players: list[dict]) -> dict[str, int]:
    NBA_HEADSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    stats = {"cached": 0, "downloaded": 0, "missing": 0}
    seen: set[int] = set()
    session = requests.Session()
    session.headers.update(NBA_HEADERS)

    for p in players:
        if not p:
            continue
        pid = int(p.get("person_id") or 0)
        name = str(p.get("name") or pid)
        if not pid or pid in seen:
            continue
        seen.add(pid)
        from sports.nba.player_library import resolve_player_photo
        team_tri = str(p.get("team") or "")
        lib_hit = resolve_player_photo(name=name, team=team_tri, nba_person_id=pid, session=session)
        out_path = NBA_HEADSHOTS_DIR / f"{pid}.png"
        lib_path = Path(lib_hit["path"]) if lib_hit.get("path") else None
        if lib_path and lib_path.is_file():
            raw = lib_path.read_bytes()
            if out_path.is_file() and out_path.read_bytes() == raw:
                stats["cached"] += 1
            else:
                out_path.write_bytes(raw)
                stats["downloaded"] += 1
                print(f"  [RETRATO FIJO OK] {name} ({pid}/{team_tri}) -> {lib_hit['status']}")
            continue
        if out_path.exists() and out_path.stat().st_size > 2000:
            stats["cached"] += 1
            continue

        ok = False
        for tpl in NBA_HEADSHOT_URLS:
            url = tpl.format(person_id=pid)
            try:
                r = session.get(url, timeout=15)
                ctype = (r.headers.get("Content-Type") or "").lower()
                if r.status_code == 200 and ctype.startswith("image/") and len(r.content) > 2000:
                    out_path.write_bytes(r.content)
                    stats["downloaded"] += 1
                    print(f"  [RETRATO OK] {name} ({pid}) -> {len(r.content)//1024} KB")
                    ok = True
                    break
            except Exception:
                continue
        if not ok:
            stats["missing"] += 1
            print(f"  [RETRATO AVISO] No disponible para {name} ({pid}); se usará dorsal.")
        time.sleep(0.12)

    return stats


def _norm(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text or "")
        if not unicodedata.combining(c)
    ).lower().strip()


def _slug(text: str) -> str:
    clean = re.sub(r"[^a-z0-9]+", "-", _norm(text)).strip("-")
    return clean or "player"


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    txt = re.sub(r"<[^>]+>", "", raw)
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def _license_ok(lic_raw: str) -> bool:
    low = (lic_raw or "").lower().strip()
    if not low:
        return False
    if any(bad in low for bad in ("fair use", "non-free", "copyrighted", "-nc", " nc", "-nd", " nd")):
        return False
    return any(ok in low for ok in ("cc0", "cc by", "cc-by", "public domain", "pd-", "pd "))


def _load_store() -> dict:
    if not NBA_CREDITS_PATH.exists():
        return {}
    try:
        return json.loads(NBA_CREDITS_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_store(store: dict) -> None:
    NBA_CREDITS_PATH.parent.mkdir(parents=True, exist_ok=True)
    NBA_CREDITS_PATH.write_text(
        json.dumps(store, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def _find_wiki_pageimage(session: requests.Session, player_name: str) -> str | None:
    name_norm = _norm(player_name)
    parts = [p for p in name_norm.split() if len(p) >= 2 and p not in {"jr", "jr.", "sr", "sr.", "ii", "iii", "iv"}]
    surname = parts[-1] if parts else name_norm

    for q in (f'"{player_name}" "basketball player"', f'"{player_name}" NBA basketball'):
        try:
            r = session.get(
                WIKI_API,
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": q,
                    "gsrlimit": 5,
                    "prop": "extracts|pageimages",
                    "exintro": 1,
                    "explaintext": 1,
                    "exsentences": 2,
                    "piprop": "name",
                    "format": "json",
                },
                timeout=12,
            )
            r.raise_for_status()
            pages = list((r.json().get("query", {}).get("pages") or {}).values())
        except Exception:
            continue

        pages.sort(key=lambda p: p.get("index", 999))
        for page in pages:
            title_norm = _norm(page.get("title", ""))
            extract_low = _norm(page.get("extract", ""))
            if surname and surname not in title_norm:
                continue
            if "basketball player" not in extract_low and "nba" not in extract_low:
                continue
            if any(bad in extract_low for bad in ("american football", "baseball", "english footballer", "boxer", "politician")):
                continue
            pimg = page.get("pageimage")
            if pimg:
                return str(pimg)
        time.sleep(0.25)
    return None


def _fetch_commons_meta(session: requests.Session, filename: str) -> dict | None:
    try:
        r = session.get(
            COMMONS_API,
            params={
                "action": "query",
                "titles": f"File:{filename}",
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "iiurlwidth": 600,
                "format": "json",
            },
            timeout=12,
        )
        r.raise_for_status()
        pages = (r.json().get("query", {}).get("pages") or {}).values()
    except Exception:
        return None

    for page in pages:
        if "missing" in page:
            return None
        infos = page.get("imageinfo") or []
        if not infos:
            return None
        ii = infos[0]
        mime = str(ii.get("mime") or "").lower()
        if mime not in ALLOWED_MIMES:
            return None
        if int(ii.get("width") or 0) < 280:
            return None
        ext = ii.get("extmetadata") or {}
        lic_short = _strip_html((ext.get("LicenseShortName") or {}).get("value", ""))
        if not _license_ok(lic_short):
            return None
        artist = _strip_html((ext.get("Artist") or {}).get("value", "")) or "Wikimedia Commons"
        # Descartar posibles fotos militares de homónimos no deportivos
        if any(tok in artist.lower() for tok in ("sgt.", "corporal", "u.s. army", "u.s. navy", "air force")):
            return None
        if len(artist) > 65:
            artist = artist[:62].rstrip() + "..."
        dl_url = ii.get("thumburl") or ii.get("url")
        if not dl_url:
            return None
        return {
            "url": dl_url,
            "source_url": ii.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/File:{filename}",
            "author": artist,
            "license": lic_short,
            "ext": ALLOWED_MIMES[mime],
        }
    return None


def ensure_photos_for_players(players: list[dict]) -> dict[str, int]:
    players_dir = NBA_MEDIA_DIR / "players"
    players_dir.mkdir(parents=True, exist_ok=True)
    store = _load_store()
    misses = store.setdefault("_misses", {})
    today = date.today()
    stats = {"cached": 0, "downloaded": 0, "skipped": 0, "missing": 0}

    seen: set[int] = set()
    session = requests.Session()
    session.headers.update(WIKI_HEADERS)
    changed = False

    for p in players:
        if not p:
            continue
        pid = int(p.get("person_id") or 0)
        name = str(p.get("name") or "").strip()
        if not pid or not name or pid in seen:
            continue
        seen.add(pid)
        key = str(pid)

        existing = store.get(key)
        if isinstance(existing, dict) and existing.get("file"):
            if (players_dir / existing["file"]).exists():
                stats["cached"] += 1
                continue

        last_miss = misses.get(key)
        if last_miss:
            try:
                if (today - date.fromisoformat(last_miss)).days < MISS_RETRY_DAYS:
                    stats["skipped"] += 1
                    continue
            except ValueError:
                pass

        pimg = _find_wiki_pageimage(session, name)
        meta = _fetch_commons_meta(session, pimg) if pimg else None
        if not meta:
            misses[key] = today.isoformat()
            stats["missing"] += 1
            changed = True
            time.sleep(0.3)
            continue

        try:
            img_r = session.get(meta["url"], timeout=20)
            img_r.raise_for_status()
            if len(img_r.content) < 4000:
                raise ValueError("Archivo demasiado pequeño")
            fname = f"{pid}_{_slug(name)}{meta['ext']}"
            (players_dir / fname).write_bytes(img_r.content)
            store[key] = {
                "name": name,
                "file": fname,
                "author": meta["author"],
                "license": meta["license"],
                "source_url": meta["source_url"],
            }
            misses.pop(key, None)
            changed = True
            stats["downloaded"] += 1
        except Exception as exc:
            print(f"  [WIKI AVISO] No se pudo descargar foto de {name}: {exc}")
            stats["missing"] += 1
        time.sleep(0.4)

    if changed:
        _save_store(store)
    return stats
