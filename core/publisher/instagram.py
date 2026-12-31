from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

ROOT_DIR = Path(__file__).resolve().parents[2]
CONTENT_DIR = ROOT_DIR / "content"
STATE_PATH = ROOT_DIR / "state" / "published.json"
MADRID_TZ = ZoneInfo("Europe/Madrid")

VALID_SLOTS = ("daily", "lupa", "previa", "historico", "balance", "mapa", "oficial", "parte")
VALID_MODES = ("carousel", "reels")
MAX_CAPTION_LEN = 2200
MAX_CAROUSEL_ITEMS = 10
DEFAULT_GRAPH_BASE = "https://graph.instagram.com"
HASHTAGS = "#NBA #Baloncesto #ElActa"


def _sanitize(text: str, secret: str) -> str:
    return text.replace(secret, "***") if secret else text


def _clean_single_line(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _format_date_es(iso_date: str) -> str:
    parts = (iso_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return iso_date


def _site_base() -> str:
    return os.environ.get("PUBLIC_SITE_URL", "").strip().rstrip("/")


def _api_base() -> str:
    base = os.environ.get("IG_GRAPH_BASE", DEFAULT_GRAPH_BASE).strip().rstrip("/")
    if not base.startswith("https://"):
        raise ValueError(f"IG_GRAPH_BASE debe empezar por https:// (actual: {base})")
    ver = os.environ.get("IG_API_VERSION", "").strip().strip("/")
    return f"{base}/{ver}" if ver else base


def _default_video_relpath(slot: str, target_date: str) -> str:
    if slot == "daily":
        return f"/nba/{target_date}/social/reel_9x16.mp4"
    if slot == "lupa":
        return f"/nba/{target_date}/lupa/lupa_9x16.mp4"
    if slot == "historico":
        return f"/nba/{target_date}/historico/historico_9x16.mp4"
    if slot == "balance":
        return f"/nba/balance/{target_date}/balance_9x16.mp4"
    if slot == "mapa":
        return f"/nba/mapa/{target_date}/mapa_9x16.mp4"
    if slot == "oficial":
        return f"/nba/oficial/{target_date}/oficial_9x16.mp4"
    if slot == "parte":
        return f"/nba/parte/{target_date}/parte_9x16.mp4"
    return f"/nba/previa/{target_date}/previa_9x16.mp4"


def _default_carousel_dir_and_rel(slot: str, target_date: str) -> tuple[Path, str]:
    if slot == "daily":
        return (
            CONTENT_DIR / "nba" / target_date / "social" / "carousel",
            f"/nba/{target_date}/social/carousel",
        )
    if slot == "lupa":
        return (
            CONTENT_DIR / "nba" / target_date / "lupa" / "carousel",
            f"/nba/{target_date}/lupa/carousel",
        )
    if slot == "historico":
        return (
            CONTENT_DIR / "nba" / target_date / "historico" / "carousel",
            f"/nba/{target_date}/historico/carousel",
        )
    if slot == "balance":
        return (
            CONTENT_DIR / "nba" / "_weekly" / target_date / "carousel",
            f"/nba/balance/{target_date}/carousel",
        )
    if slot == "mapa":
        return (
            CONTENT_DIR / "nba" / "_mapa" / target_date / "carousel",
            f"/nba/mapa/{target_date}/carousel",
        )
    if slot == "oficial":
        return (
            CONTENT_DIR / "nba" / "_oficial" / target_date / "carousel",
            f"/nba/oficial/{target_date}/carousel",
        )
    if slot == "parte":
        return (
            CONTENT_DIR / "nba" / "_parte" / target_date / "carousel",
            f"/nba/parte/{target_date}/carousel",
        )
    return (
        CONTENT_DIR / "nba" / "_previews" / target_date / "carousel",
        f"/nba/previa/{target_date}/carousel",
    )


def _list_carousel_files(carousel_dir: Path) -> list[Path]:
    manifest = carousel_dir / "manifest.json"
    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding="utf-8"))
        names = [str(n).strip() for n in (data.get("slides") or []) if str(n).strip()]
        files = [carousel_dir / n for n in names if (carousel_dir / n).is_file()]
        if files:
            return files
    return sorted(p for p in carousel_dir.glob("slide_*.jpg") if p.is_file())


def _finalize_caption(body: str, web_url: str | None) -> str:
    clean_body = str(body or "").strip()
    parts = [clean_body]
    if web_url:
        parts.append(web_url.strip())
    parts.append(HASHTAGS)
    full = "\n\n".join(p for p in parts if p)
    if len(full) <= MAX_CAPTION_LEN:
        return full

    tail = "\n\n".join(p for p in (web_url, HASHTAGS) if p)
    budget = MAX_CAPTION_LEN - len(tail) - 3
    if budget <= 0:
        return full[:MAX_CAPTION_LEN].rstrip()
    return clean_body[:budget].rstrip() + "…\n\n" + tail


def build_caption_from_daily(edition_path: Path, target_date: str) -> str:
    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    slate_date = str(edition.get("slate_date") or target_date)
    date_es = _format_date_es(slate_date)
    games = [g for g in (edition.get("games") or []) if isinstance(g, dict)]
    mvp = edition.get("mvp") if isinstance(edition.get("mvp"), dict) else {}
    anomalies = [str(a).strip() for a in (edition.get("anomalies") or []) if str(a).strip()]

    lines = [
        "EL ACTA · RESUMEN DIARIO NBA",
        f"Jornada {date_es} · {len(games)} partidos",
    ]

    mvp_full = _clean_single_line(mvp.get("name") or mvp.get("short_name") or "")
    if mvp_full:
        team = _clean_single_line(mvp.get("team") or "")
        opp = _clean_single_line(mvp.get("opp") or "")
        score_line = _clean_single_line(mvp.get("score_line") or "")
        match_info = f"{team} vs {opp}" if (team and opp) else team
        if score_line:
            match_info = f"{match_info}, {score_line}".strip(", ")
        stats = []
        for field, label in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST")):
            if mvp.get(field) is not None:
                stats.append(f"{mvp[field]} {label}")
        if mvp.get("fg"):
            stats.append(f"{mvp['fg']} TC")
        if mvp.get("tp"):
            stats.append(f"{mvp['tp']} 3P")
        head = f"MVP: {mvp_full}" + (f" ({match_info})" if match_info else "")
        if stats:
            head += " · " + " · ".join(stats)
        lines.extend(["", head])

    if games:
        lines.extend(["", "Marcadores finales:"])
        for g in games:
            lines.append(
                f"- {g.get('away', '')} {g.get('away_score', '')}-{g.get('home_score', '')} {g.get('home', '')}"
            )

    if anomalies:
        lines.extend(["", "Destacados:"])
        for item in anomalies[:3]:
            lines.append(f"- {item}")

    spanish = edition.get("spanish") if isinstance(edition.get("spanish"), dict) else {}
    sp_players = [p for p in (spanish.get("players") or []) if isinstance(p, dict)]
    if sp_players:
        sp_mode = str(spanish.get("mode") or "none")
        sp_hero = spanish.get("hero") if isinstance(spanish.get("hero"), dict) else {}
        lines.extend(["", "Españoles en la NBA:"])
        if sp_mode in ("mvp", "single") and sp_hero:
            tag = "MVP español" if sp_mode == "mvp" else "Único en pista"
            h_name = _clean_single_line(sp_hero.get("name") or "")
            h_gm = f"{float(sp_hero.get('game_score') or 0):.1f}".replace(".", ",")
            lines.append(
                f"- {tag}: {h_name} ({sp_hero.get('team', '')}) · "
                f"{sp_hero.get('pts', 0)} PTS · {sp_hero.get('reb', 0)} REB · {sp_hero.get('ast', 0)} AST "
                f"({sp_hero.get('minutes', '0:00')} min, GmSc {h_gm})"
            )
            others = [p for p in sp_players if not (p.get("person_id") == sp_hero.get("person_id") and p.get("name") == sp_hero.get("name"))]
            for op in [p for p in others if p.get("played")]:
                lines.append(
                    f"- {_clean_single_line(op.get('name') or '')} ({op.get('team', '')}): "
                    f"{op.get('pts', 0)} PTS · {op.get('reb', 0)} REB · {op.get('ast', 0)} AST"
                )
            other_abs = [p for p in others if not p.get("played")]
            if other_abs:
                abs_txt = ", ".join(
                    f"{_clean_single_line(p.get('short_name') or p.get('name') or '')} ({str(p.get('status_label') or '').lower()})"
                    for p in other_abs
                )
                lines.append(f"- Sin minutos: {abs_txt}")
        else:
            sp_sum = _clean_single_line(spanish.get("summary_line") or "sin jugadores en pista")
            lines.append(f"- Noche sin españoles en pista ({sp_sum}).")

    base = _site_base()
    web_url = f"Edición completa: {base}/nba/{slate_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)


def build_caption_from_lupa(text_path: Path, target_date: str) -> str:
    raw = text_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {text_path}")
    base = _site_base()
    web_url = f"La lupa completa: {base}/nba/{target_date}/lupa/index.html" if base else None
    return _finalize_caption(raw, web_url)


def build_caption_from_previa(text_path: Path, target_date: str) -> str:
    raw = text_path.read_text(encoding="utf-8").strip()
    if not raw:
        raise ValueError(f"El archivo de texto está vacío: {text_path}")
    base = _site_base()
    web_url = f"La previa completa: {base}/nba/previa/{target_date}/index.html" if base else None
    return _finalize_caption(raw, web_url)


def build_caption_from_historico(historico_path: Path, target_date: str) -> str:
    data = json.loads(historico_path.read_text(encoding="utf-8"))
    label = _clean_single_line(data.get("label") or "ANOMALÍA")
    title = _clean_single_line(data.get("title") or "")
    hero = _clean_single_line(data.get("hero") or "")
    hero_sub = _clean_single_line(data.get("hero_sub") or "")
    headline = _clean_single_line(data.get("headline") or "")
    note = _clean_single_line(data.get("note") or "")
    date_es = _format_date_es(str(data.get("slate_date") or target_date))

    lines = [f"EL ACTA · {label} NBA", f"Jornada {date_es}"]
    if title and hero_sub and title.lower() in hero_sub.lower():
        head = " · ".join(p for p in (hero, hero_sub) if p)
    else:
        head = " · ".join(p for p in (title, hero, hero_sub) if p)
    if head:
        lines.extend(["", head])
    if headline:
        lines.extend(["", headline])
    if note:
        lines.append(note)

    base = _site_base()
    web_url = f"Registro completo: {base}/nba/{target_date}/historico/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)



def build_caption_from_balance(balance_path: Path, target_date: str) -> str:
    data = json.loads(balance_path.read_text(encoding="utf-8"))
    rng = _clean_single_line(data.get("display_range_es") or target_date)
    wlabel = _clean_single_line(data.get("window_label") or "")
    headline = _clean_single_line(data.get("headline") or "")
    note = _clean_single_line(data.get("note") or "")

    lines = ["EL ACTA · BALANCE SEMANAL NBA", f"{rng} ({wlabel})" if wlabel else rng]
    if headline:
        lines.extend(["", headline])
    if note:
        lines.append(note)

    top_teams = data.get("top_teams") or []
    if top_teams:
        lines.append("")
        lines.append("Equipos destacados:")
        for t in top_teams[:3]:
            diff = int(t.get("diff", 0))
            ds = f"+{diff}" if diff > 0 else (f"−{abs(diff)}" if diff < 0 else "0")
            lines.append(f"· {t.get('tricode', '')}: {t.get('record', '')} ({ds})")

    base = _site_base()
    web_url = f"Balance completo: {base}/nba/balance/{target_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)



def build_caption_from_mapa(mapa_path: Path, target_date: str) -> str:
    data = json.loads(mapa_path.read_text(encoding="utf-8"))
    dlabel = _clean_single_line(data.get("display_date_es") or target_date)
    headline = _clean_single_line(data.get("headline") or "")
    note = _clean_single_line(data.get("note") or "")
    lines = ["EL ACTA · EL MAPA NBA", f"Foto de los 30 equipos · {dlabel}"]
    if headline:
        lines.extend(["", headline])
    if note:
        lines.append(note)
    top_off = data.get("top_offense") or []
    top_def = data.get("top_defense") or []
    if top_off and top_def:
        lines.append("")
        lines.append(f"Ataque líder: {top_off[0].get('tricode', '')} ({str(top_off[0].get('pf_pg', '')).replace('.', ',')} pts/PJ)")
        lines.append(f"Defensa líder: {top_def[0].get('tricode', '')} ({str(top_def[0].get('pa_pg', '')).replace('.', ',')} encajados/PJ)")
    base = _site_base()
    web_url = f"Mapa completo (30 equipos): {base}/nba/mapa/{target_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)



def build_caption_from_oficial(oficial_path: Path, target_date: str) -> str:
    data = json.loads(oficial_path.read_text(encoding="utf-8"))
    dlabel = _clean_single_line(data.get("display_date_es") or target_date[:10])
    evs = data.get("events") or []

    if len(evs) > 1:
        lines = [f"EL ACTA · {len(evs)} MOVIMIENTOS OFICIALES ({dlabel})", ""]
        for idx, ev_i in enumerate(evs, 1):
            b_i = _clean_single_line(ev_i.get("badge_es") or "OFICIAL")
            if ev_i.get("kind") == "trade" and ev_i.get("other_team"):
                act = next((a for a in (ev_i.get("actions") or []) if a.get("kind") == "trade"), {})
                t_in = _clean_single_line(act.get("team") or ev_i.get("team") or "")
                t_out = _clean_single_line(act.get("other_team") or ev_i.get("other_team") or "")
                in_items = [_clean_single_line(x) for x in (act.get("in_assets") or []) if _clean_single_line(x)]
                out_items = [_clean_single_line(x) for x in (act.get("out_assets") or []) if _clean_single_line(x)]
                lines.append(f"{idx}. [{b_i}] {t_in} ⇄ {t_out}")
                if in_items:
                    lines.append(f"→ A {t_in}: {', '.join(in_items)}.")
                if out_items:
                    lines.append(f"→ A {t_out}: {', '.join(out_items)}.")
            else:
                summ = _clean_single_line(ev_i.get("summary_es") or ev_i.get("headline") or "")
                lines.append(f"{idx}. [{b_i}] {summ}" if summ else f"{idx}. [{b_i}] Movimiento confirmado.")
            if idx < len(evs):
                lines.append("")
    else:
        ev = evs[0] if evs else {}
        badge = _clean_single_line(ev.get("badge_es") or "OFICIAL")
        headline = _clean_single_line(data.get("headline") or "")
        lines = [f"EL ACTA · {badge} OFICIAL", f"{headline} ({dlabel})" if headline else dlabel, ""]

        if ev.get("kind") == "trade" and ev.get("other_team"):
            act = next((a for a in (ev.get("actions") or []) if a.get("kind") == "trade"), {})
            t_in = _clean_single_line(act.get("team") or ev.get("team") or "")
            t_out = _clean_single_line(act.get("other_team") or ev.get("other_team") or "")
            in_items = [_clean_single_line(x) for x in (act.get("in_assets") or []) if _clean_single_line(x)]
            out_items = [_clean_single_line(x) for x in (act.get("out_assets") or []) if _clean_single_line(x)]
            if in_items:
                lines.append(f"→ A {t_in}: {', '.join(in_items)}.")
            if out_items:
                lines.append(f"→ A {t_out}: {', '.join(out_items)}.")
        else:
            summ = _clean_single_line(ev.get("summary_es") or "")
            if summ:
                lines.append(summ)

    hero = data.get("hero_player") or {}
    hstats = hero.get("stats") or {}
    stat_lbl = _clean_single_line(hstats.get("label_es") or "")
    scope = str(hstats.get("scope") or "")
    season_tag = _clean_single_line(hstats.get("season_tag") or "")
    if hero.get("name") and stat_lbl:
        hname = _clean_single_line(hero["name"])
        has_nums = all(hstats.get(k) is not None for k in ("pts", "reb", "ast", "gp")) and bool(hstats.get("gp"))
        if scope == "career" and has_nums:
            lines.extend(["", f"En portada: {hname} ({hstats['pts']:.1f} PTS · {hstats['reb']:.1f} REB · {hstats['ast']:.1f} AST en {hstats['gp']} PJ de carrera NBA)."])
        elif scope == "season" and season_tag and has_nums:
            lines.extend(["", f"En portada: {hname} ({hstats['pts']:.1f} PTS · {hstats['reb']:.1f} REB · {hstats['ast']:.1f} AST en {hstats['gp']} PJ · temp. {season_tag})."])
        else:
            lines.extend(["", f"En portada: {hname} ({stat_lbl})."])

    src_name = _clean_single_line(data.get("source_name") or "ESPN NBA Transactions")
    conf_lbl = "Movimientos confirmados" if len(evs) > 1 else "Movimiento confirmado"
    lines.extend(["", f"Fuente: {src_name}. {conf_lbl}, sin rumores ni cifras no oficiales."])
    base = _site_base()
    web_url = f"Registro verificado: {base}/nba/oficial/{target_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)




def build_caption_from_parte(parte_path: Path, target_date: str) -> str:
    data = json.loads(parte_path.read_text(encoding="utf-8"))
    dlabel = _clean_single_line(data.get("display_date_es") or target_date)
    cnt = data.get("counts") or {}
    lines = [
        f"EL ACTA · PARTE MÉDICO NBA ({dlabel})",
        f"{cnt.get('games', 0)} partidos · {cnt.get('out', 0)} bajas · {cnt.get('watch', 0)} en seguimiento.",
        "",
    ]
    used = sum(len(x) + 1 for x in lines)
    budget = 1780
    for g in data.get("games") or []:
        all_p = (g.get("away_injuries") or []) + (g.get("home_injuries") or [])
        hdr = f"• {g.get('matchup', '')} ({g.get('tipoff_es', '')})"
        if not all_p and not (g.get("returned") or []):
            block = f"{hdr}: sin parte."
        else:
            all_p.sort(key=lambda x: (x.get("status_prio", 9), -float(x.get("impact_score") or 0.0)))
            top = [f"{p['name']} ({p['team']}, {p['status_es']})" for p in all_p[:4]]
            rest = len(all_p) - len(top)
            tail = f" +{rest} en carrusel/web" if rest > 0 else ""
            block = f"{hdr}: {', '.join(top)}{tail}."
            if g.get("returned"):
                rn = ", ".join(r["name"] for r in g["returned"])
                block += f" Salen del parte: {rn}."
        if used + len(block) + 1 > budget:
            lines.append("…resto de partidos en el carrusel y la web.")
            break
        lines.append(block)
        used += len(block) + 1
    src_name = _clean_single_line(data.get("source_name") or "ESPN NBA Injuries")
    lines.extend(["", f"Fuente: {src_name}. Sin rumores ni plazos no oficiales."])
    base = _site_base()
    web_url = f"Parte completo: {base}/nba/parte/{target_date}/index.html" if base else None
    return _finalize_caption("\n".join(lines), web_url)


def load_state() -> dict[str, Any]:
    if not STATE_PATH.exists():
        return {}
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".published_", suffix=".tmp", dir=str(STATE_PATH.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, STATE_PATH)
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def find_existing_upload(
    state: dict[str, Any], target_date: str, slot: str
) -> dict[str, Any] | None:
    entries = state.get("instagram", {}).get(target_date, [])
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if isinstance(entry, dict) and entry.get("slot") == slot and entry.get("media_id"):
            return entry
    return None


def _safe_error_detail(resp: requests.Response, token: str) -> str:
    try:
        data = resp.json()
    except ValueError:
        return _sanitize(resp.text[:300].strip() or "sin detalle", token)
    err = data.get("error")
    if isinstance(err, dict):
        msg = str(err.get("message") or err.get("error_user_msg") or "").strip()
        code = err.get("code")
        subcode = err.get("error_subcode")
        extra = f" (code={code}" + (f", subcode={subcode}" if subcode else "") + ")" if code else ""
        return _sanitize((msg + extra).strip() or "error sin mensaje", token)
    return _sanitize(str(err or data)[:300], token)


def check_public_media_url(
    media_url: str, retries: int = 1, delay_s: float = 10.0, label: str = "Medio"
) -> dict[str, Any]:
    if not media_url.startswith("https://"):
        raise ValueError(f"Instagram requiere URL HTTPS (actual: {media_url})")
    last: dict[str, Any] = {
        "ok": False,
        "status": 0,
        "content_type": "",
        "content_length": "",
    }
    attempts = max(1, retries)
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.head(media_url, allow_redirects=True, timeout=15)
            try:
                if resp.status_code == 405:
                    resp.close()
                    resp = requests.get(
                        media_url,
                        headers={"Range": "bytes=0-1"},
                        stream=True,
                        allow_redirects=True,
                        timeout=15,
                    )
                ct = resp.headers.get("Content-Type", "")
                is_html = ct.lower().startswith("text/html")
                last = {
                    "ok": (resp.status_code in (200, 206)) and (not is_html),
                    "status": resp.status_code,
                    "content_type": ct,
                    "content_length": resp.headers.get("Content-Length", ""),
                }
            finally:
                resp.close()
        except requests.RequestException as exc:
            last = {
                "ok": False,
                "status": 0,
                "content_type": "",
                "content_length": "",
                "error": str(exc),
            }
        if last["ok"]:
            return last
        retryable = (
            last["status"] in (0, 200, 206, 404, 408, 425, 429) or last["status"] >= 500
        )
        if attempt < attempts and retryable:
            print(
                f"{label} aún no disponible (intento {attempt}/{attempts}, "
                f"HTTP {last['status']}, {last['content_type']}); reintentando en {int(delay_s)}s..."
            )
            time.sleep(delay_s)
            continue
        break
    return last


def check_public_video_url(
    video_url: str, retries: int = 1, delay_s: float = 10.0
) -> dict[str, Any]:
    return check_public_media_url(video_url, retries=retries, delay_s=delay_s, label="MP4")


def resolve_ig_user_id(api_base: str, token: str, explicit_id: str) -> str:
    if explicit_id:
        return explicit_id
    try:
        resp = requests.get(
            f"{api_base}/me",
            params={"fields": "user_id,id,username", "access_token": token},
            timeout=30,
        )
    except requests.RequestException as exc:
        raise RuntimeError(f"Error de red consultando /me: {_sanitize(str(exc), token)}") from None
    if resp.status_code != 200:
        raise RuntimeError(
            f"Consulta /me falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    data = resp.json()
    ig_id = str(data.get("user_id") or data.get("id") or "").strip()
    if not ig_id:
        raise RuntimeError("La respuesta de /me no incluyó user_id ni id.")
    return ig_id


def create_reel_container(
    api_base: str, ig_user_id: str, token: str, video_url: str, caption: str
) -> str:
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media",
            data={
                "media_type": "REELS",
                "video_url": video_url,
                "caption": caption,
                "share_to_feed": "true",
                "access_token": token,
            },
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red creando contenedor Reel: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Creación de contenedor Reel falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    creation_id = str(resp.json().get("id") or "").strip()
    if not creation_id:
        raise RuntimeError("Instagram no devolvió id del contenedor de vídeo.")
    return creation_id


def create_image_container(
    api_base: str,
    ig_user_id: str,
    token: str,
    image_url: str,
    is_carousel_item: bool = False,
    caption: str = "",
) -> str:
    payload: dict[str, str] = {
        "image_url": image_url,
        "access_token": token,
    }
    if is_carousel_item:
        payload["is_carousel_item"] = "true"
    elif caption:
        payload["caption"] = caption
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media",
            data=payload,
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red creando contenedor imagen: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Creación de contenedor imagen falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    creation_id = str(resp.json().get("id") or "").strip()
    if not creation_id:
        raise RuntimeError("Instagram no devolvió id del contenedor de imagen.")
    return creation_id


def create_carousel_container(
    api_base: str, ig_user_id: str, token: str, child_ids: list[str], caption: str
) -> str:
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media",
            data={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": caption,
                "access_token": token,
            },
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red creando contenedor carrusel: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Creación de contenedor carrusel falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    creation_id = str(resp.json().get("id") or "").strip()
    if not creation_id:
        raise RuntimeError("Instagram no devolvió id del contenedor de carrusel.")
    return creation_id


def wait_for_container(
    api_base: str,
    creation_id: str,
    token: str,
    max_wait_s: int = 180,
    poll_s: int = 5,
    allow_empty_status: bool = False,
) -> None:
    deadline = time.monotonic() + max_wait_s
    last_status = ""
    empty_hits = 0
    while time.monotonic() < deadline:
        try:
            resp = requests.get(
                f"{api_base}/{creation_id}",
                params={"fields": "status_code,status", "access_token": token},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Error de red consultando estado del contenedor: {_sanitize(str(exc), token)}"
            ) from None
        if resp.status_code != 200:
            raise RuntimeError(
                f"Estado del contenedor falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
            )
        data = resp.json()
        code = str(data.get("status_code") or "").upper()
        last_status = str(data.get("status") or code)
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(
                f"Instagram rechazó el procesamiento ({code}): {last_status}"
            )
        if allow_empty_status and not code:
            empty_hits += 1
            if empty_hits >= 2:
                return
        time.sleep(poll_s)
    raise RuntimeError(
        f"Tiempo agotado esperando procesamiento de Instagram (último estado: {last_status})."
    )


def publish_container(
    api_base: str, ig_user_id: str, creation_id: str, token: str
) -> str:
    try:
        resp = requests.post(
            f"{api_base}/{ig_user_id}/media_publish",
            data={
                "creation_id": creation_id,
                "access_token": token,
            },
            timeout=60,
        )
    except requests.RequestException as exc:
        raise RuntimeError(
            f"Error de red publicando en Instagram: {_sanitize(str(exc), token)}"
        ) from None
    if resp.status_code not in (200, 201):
        raise RuntimeError(
            f"media_publish falló ({resp.status_code}): {_safe_error_detail(resp, token)}"
        )
    media_id = str(resp.json().get("id") or "").strip()
    if not media_id:
        raise RuntimeError("media_publish no devolvió media_id.")
    return media_id


def fetch_permalink(api_base: str, media_id: str, token: str) -> str:
    try:
        resp = requests.get(
            f"{api_base}/{media_id}",
            params={"fields": "permalink", "access_token": token},
            timeout=20,
        )
        if resp.status_code == 200:
            return str(resp.json().get("permalink") or "").strip()
    except requests.RequestException:
        pass
    return ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Publica carruseles 4:5 (por defecto) o Reels 9:16 de El Acta en Instagram."
    )
    parser.add_argument("--date", required=True, help="Fecha NBA YYYY-MM-DD")
    parser.add_argument(
        "--slot",
        choices=VALID_SLOTS,
        default="daily",
        help="Slot editorial: daily (07:45), lupa (13:07) o previa (19:07)",
    )
    parser.add_argument(
        "--mode",
        choices=VALID_MODES,
        default="carousel",
        help="Formato de publicación: carousel (por defecto) o reels",
    )
    parser.add_argument("--video-url", help="URL pública HTTPS alternativa al MP4 (solo mode=reels)")
    parser.add_argument(
        "--force", action="store_true", help="Publicar aunque ya figure en state/published.json"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Validar caption, archivos locales y URLs sin publicar"
    )
    parser.add_argument(
        "--check-url", action="store_true", help="Comprobar HTTP HEAD de las URLs públicas también en dry-run"
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.slot == "oficial" and re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:-\d{2})?", args.date):
            datetime.strptime(args.date[:10], "%Y-%m-%d")
        else:
            datetime.strptime(args.date, "%Y-%m-%d")
    except ValueError:
        print(f"ERROR: fecha inválida '{args.date}' (esperado YYYY-MM-DD).", file=sys.stderr)
        return 2

    day_dir = CONTENT_DIR / "nba" / args.date
    previa_dir = CONTENT_DIR / "nba" / "_previews" / args.date

    if args.slot == "daily":
        local_video = day_dir / "social" / "reel_9x16.mp4"
        edition_path = day_dir / "edition.json"
        if not edition_path.exists():
            print(f"ERROR: no existe {edition_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_daily(edition_path, args.date)
    elif args.slot == "lupa":
        local_video = day_dir / "lupa" / "lupa_9x16.mp4"
        text_path = day_dir / "lupa" / "lupa.txt"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_lupa(text_path, args.date)
    elif args.slot == "historico":
        local_video = day_dir / "historico" / "historico_9x16.mp4"
        historico_json = day_dir / "historico" / "historico.json"
        if not historico_json.exists():
            print(f"SKIP: Instagram (historico/{args.date}) sin evaluación previa.")
            return 0
        hdata = json.loads(historico_json.read_text(encoding="utf-8"))
        if not hdata.get("triggered"):
            print(f"SKIP: Instagram (historico/{args.date}) sin umbral superado.")
            return 0
        caption = build_caption_from_historico(historico_json, args.date)
    elif args.slot == "balance":
        weekly_dir = CONTENT_DIR / "nba" / "_weekly" / args.date
        local_video = weekly_dir / "balance_9x16.mp4"
        balance_json = weekly_dir / "balance.json"
        if not balance_json.exists():
            print(f"ERROR: no existe {balance_json}", file=sys.stderr)
            return 1
        caption = build_caption_from_balance(balance_json, args.date)
    elif args.slot == "mapa":
        mapa_dir = CONTENT_DIR / "nba" / "_mapa" / args.date
        local_video = mapa_dir / "mapa_9x16.mp4"
        mapa_json = mapa_dir / "mapa.json"
        if not mapa_json.exists():
            print(f"ERROR: no existe {mapa_json}", file=sys.stderr)
            return 1
        caption = build_caption_from_mapa(mapa_json, args.date)
    elif args.slot == "oficial":
        of_dir = CONTENT_DIR / "nba" / "_oficial" / args.date
        local_video = of_dir / "oficial_9x16.mp4"
        of_json = of_dir / "oficial.json"
        if not of_json.exists():
            print(f"ERROR: no existe {of_json}", file=sys.stderr)
            return 1
        caption = build_caption_from_oficial(of_json, args.date)
    elif args.slot == "parte":
        pm_dir = CONTENT_DIR / "nba" / "_parte" / args.date
        local_video = pm_dir / "parte_9x16.mp4"
        pm_json = pm_dir / "parte.json"
        if not pm_json.exists():
            print(f"ERROR: no existe {pm_json}", file=sys.stderr)
            return 1
        caption = build_caption_from_parte(pm_json, args.date)
    else:
        previa_json = previa_dir / "previa.json"
        if previa_json.exists():
            pdata = json.loads(previa_json.read_text(encoding="utf-8"))
            if int(pdata.get("games_count", len(pdata.get("games") or []))) == 0:
                print(f"SKIP: Instagram (previa/{args.date}) sin partidos programados.")
                return 0
        local_video = previa_dir / "previa_9x16.mp4"
        text_path = previa_dir / "previa.txt"
        if not text_path.exists():
            print(f"ERROR: no existe el texto {text_path}", file=sys.stderr)
            return 1
        caption = build_caption_from_previa(text_path, args.date)

    base = _site_base()
    state = load_state()
    existing = find_existing_upload(state, args.date, args.slot)
    if existing and not args.force and not args.dry_run:
        print(
            f"SKIP: Instagram ({args.date}/{args.slot}) ya publicado -> "
            f"{existing.get('permalink') or existing.get('media_id')}"
        )
        return 0

    env_status = {
        "IG_ACCESS_TOKEN": bool(os.environ.get("IG_ACCESS_TOKEN", "").strip()),
        "IG_USER_ID": bool(os.environ.get("IG_USER_ID", "").strip()),
        "PUBLIC_SITE_URL": bool(base),
    }

    if args.mode == "carousel":
        carousel_dir, rel_dir = _default_carousel_dir_and_rel(args.slot, args.date)
        slide_files = _list_carousel_files(carousel_dir)
        if not slide_files:
            print(
                f"ERROR: no hay láminas JPEG en {carousel_dir} "
                f"(ejecuta primero: python -m core.renderer.carousel_4x5 --slot {args.slot} --date {args.date})",
                file=sys.stderr,
            )
            return 1
        if len(slide_files) > MAX_CAROUSEL_ITEMS:
            print(f"AVISO: recortando carrusel de {len(slide_files)} a {MAX_CAROUSEL_ITEMS} láminas (límite Instagram).")
            slide_files = slide_files[:MAX_CAROUSEL_ITEMS]
        slide_urls = [f"{base}{rel_dir}/{p.name}" for p in slide_files] if base else []

        if args.dry_run:
            total_kb = sum(p.stat().st_size for p in slide_files) // 1024
            print(f"DRY-RUN OK · {args.date}/{args.slot} (mode=carousel)")
            print(f"Láminas locales: {len(slide_files)} ({total_kb} KB) en {carousel_dir}")
            for p in slide_files:
                print(f"  - {p.name} ({p.stat().st_size // 1024} KB)")
            print(f"API base: {_api_base()}")
            if slide_urls:
                print(f"URLs públicas: {len(slide_urls)} (primera: {slide_urls[0]})")
                if args.check_url:
                    print(f"Sondeo primera URL: {check_public_media_url(slide_urls[0], label='JPG')}")
            else:
                print("URLs públicas: (falta PUBLIC_SITE_URL)")
            print(f"Ya publicado en state: {'sí' if existing else 'no'}")
            print(f"Variables presentes en entorno: {env_status}")
            print(f"Caption ({len(caption)}/{MAX_CAPTION_LEN} chars):\n---\n{caption}\n---")
            return 0

        token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
        if not token:
            print("ERROR: falta variable de entorno IG_ACCESS_TOKEN", file=sys.stderr)
            return 1
        if not slide_urls:
            print("ERROR: falta PUBLIC_SITE_URL para publicar carrusel en Instagram", file=sys.stderr)
            return 1

        try:
            for idx, url in enumerate(slide_urls):
                retries = 10 if idx == 0 else 6
                delay_s = 10.0 if idx == 0 else 5.0
                probe = check_public_media_url(url, retries=retries, delay_s=delay_s, label=f"Lámina {idx + 1}")
                if not probe["ok"]:
                    raise RuntimeError(
                        f"La URL pública de la lámina {idx + 1} no está disponible "
                        f"(HTTP {probe['status']}, {probe['content_type']}): {url}"
                    )

            api_base = _api_base()
            ig_user_id = resolve_ig_user_id(
                api_base, token, os.environ.get("IG_USER_ID", "").strip()
            )
            if len(slide_urls) == 1:
                media_type = "IMAGE"
                creation_id = create_image_container(
                    api_base, ig_user_id, token, slide_urls[0], is_carousel_item=False, caption=caption
                )
                wait_for_container(
                    api_base, creation_id, token, max_wait_s=90, poll_s=3, allow_empty_status=True
                )
            else:
                media_type = "CAROUSEL"
                child_ids: list[str] = []
                for idx, url in enumerate(slide_urls, 1):
                    cid = create_image_container(
                        api_base, ig_user_id, token, url, is_carousel_item=True
                    )
                    wait_for_container(
                        api_base, cid, token, max_wait_s=90, poll_s=3, allow_empty_status=True
                    )
                    child_ids.append(cid)
                    print(f"Contenedor lámina {idx}/{len(slide_urls)} listo: {cid}")
                creation_id = create_carousel_container(
                    api_base, ig_user_id, token, child_ids, caption
                )
                wait_for_container(
                    api_base, creation_id, token, max_wait_s=120, poll_s=3, allow_empty_status=True
                )

            media_id = publish_container(api_base, ig_user_id, creation_id, token)
            permalink = fetch_permalink(api_base, media_id, token)
        except Exception as exc:
            print(f"ERROR Instagram ({args.date}/{args.slot}): {_sanitize(str(exc), token)}", file=sys.stderr)
            return 1

        state.setdefault("instagram", {}).setdefault(args.date, []).append(
            {
                "slot": args.slot,
                "media_type": media_type,
                "media_id": media_id,
                "creation_id": creation_id,
                "permalink": permalink,
                "slide_count": len(slide_urls),
                "slide_urls": slide_urls,
                "uploaded_at": datetime.now(MADRID_TZ).isoformat(),
            }
        )
        save_state(state)
        print(f"OK Instagram {media_type} publicado ({args.slot}, {len(slide_urls)} láminas): {permalink or media_id}")
        return 0

    # --- Respaldo mode=reels ---
    if not args.video_url and not local_video.exists():
        print(f"ERROR: no existe el vídeo local {local_video}", file=sys.stderr)
        return 1
    video_url = (args.video_url or "").strip() or (
        f"{base}{_default_video_relpath(args.slot, args.date)}" if base else ""
    )

    if args.dry_run:
        print(f"DRY-RUN OK · {args.date}/{args.slot} (mode=reels)")
        if local_video.exists():
            print(f"Vídeo local: {local_video} ({local_video.stat().st_size / (1024 * 1024):.2f} MB)")
        print(f"API base: {_api_base()}")
        print(f"URL pública vídeo: {video_url or '(falta PUBLIC_SITE_URL)'}")
        if video_url and args.check_url:
            print(f"Sondeo URL pública: {check_public_video_url(video_url)}")
        print(f"Ya publicado en state: {'sí' if existing else 'no'}")
        print(f"Variables presentes en entorno: {env_status}")
        print(f"Caption ({len(caption)}/{MAX_CAPTION_LEN} chars):\n---\n{caption}\n---")
        return 0

    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    if not token:
        print("ERROR: falta variable de entorno IG_ACCESS_TOKEN", file=sys.stderr)
        return 1
    if not video_url:
        print("ERROR: falta PUBLIC_SITE_URL o --video-url para Instagram Reels", file=sys.stderr)
        return 1

    try:
        probe = check_public_video_url(video_url, retries=10, delay_s=10.0)
        if not probe["ok"]:
            raise RuntimeError(
                f"La URL pública del MP4 no está disponible (HTTP {probe['status']}): {video_url}"
            )
        api_base = _api_base()
        ig_user_id = resolve_ig_user_id(
            api_base, token, os.environ.get("IG_USER_ID", "").strip()
        )
        creation_id = create_reel_container(api_base, ig_user_id, token, video_url, caption)
        print(f"Contenedor Reel creado: {creation_id}. Esperando procesamiento...")
        wait_for_container(api_base, creation_id, token)
        media_id = publish_container(api_base, ig_user_id, creation_id, token)
        permalink = fetch_permalink(api_base, media_id, token)
    except Exception as exc:
        print(f"ERROR Instagram ({args.date}/{args.slot}): {_sanitize(str(exc), token)}", file=sys.stderr)
        return 1

    state.setdefault("instagram", {}).setdefault(args.date, []).append(
        {
            "slot": args.slot,
            "media_type": "REELS",
            "media_id": media_id,
            "creation_id": creation_id,
            "permalink": permalink,
            "video_url": video_url,
            "uploaded_at": datetime.now(MADRID_TZ).isoformat(),
        }
    )
    save_state(state)
    print(f"OK Instagram Reel publicado ({args.slot}): {permalink or media_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
