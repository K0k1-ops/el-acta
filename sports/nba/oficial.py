from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import sys
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse

import requests

from core.config import CONTENT_DIR, NBA_MEDIA_DIR, ROOT
from core.linter_es import lint_text

STATE_PATH = ROOT / "state" / "oficial_seen.json"
OFICIAL_HEADSHOTS_DIR = NBA_MEDIA_DIR / "oficial_headshots"

ESPN_TX_URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/transactions?limit={limit}"
ESPN_SEARCH_URL = "https://site.api.espn.com/apis/search/v2?query={q}&limit=5&type=player"
ESPN_OVERVIEW_URL = "https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{aid}/overview"
ESPN_HEADSHOT_URL = "https://a.espncdn.com/i/headshots/nba/players/full/{aid}.png"
SOURCE_NAME = "ESPN NBA Transactions"

ALLOWED_SOURCE_HOSTS = {
    "site.api.espn.com",
    "cdn.nba.com",
    "www.nba.com",
    "pr.nba.com",
}

MESES_CORTO = [
    "", "ene", "feb", "mar", "abr", "may", "jun",
    "jul", "ago", "sep", "oct", "nov", "dic",
]

TRICODE_MAP = {
    "NO": "NOP", "NOP": "NOP", "NOH": "NOP",
    "WSH": "WAS", "WAS": "WAS",
    "UTAH": "UTA", "UTA": "UTA",
    "GS": "GSW", "GSW": "GSW",
    "SA": "SAS", "SAS": "SAS",
    "NY": "NYK", "NYK": "NYK",
    "BRK": "BKN", "BKN": "BKN", "NJ": "BKN",
    "PHO": "PHX", "PHX": "PHX",
    "CHO": "CHA", "CHA": "CHA",
}

TEAM_NAME_TO_TRICODE = {
    "atlanta hawks": "ATL", "atlanta": "ATL", "hawks": "ATL",
    "boston celtics": "BOS", "boston": "BOS", "celtics": "BOS",
    "brooklyn nets": "BKN", "brooklyn": "BKN", "nets": "BKN",
    "charlotte hornets": "CHA", "charlotte": "CHA", "hornets": "CHA",
    "chicago bulls": "CHI", "chicago": "CHI", "bulls": "CHI",
    "cleveland cavaliers": "CLE", "cleveland": "CLE", "cavaliers": "CLE", "cavs": "CLE",
    "dallas mavericks": "DAL", "dallas": "DAL", "mavericks": "DAL", "mavs": "DAL",
    "denver nuggets": "DEN", "denver": "DEN", "nuggets": "DEN",
    "detroit pistons": "DET", "detroit": "DET", "pistons": "DET",
    "golden state warriors": "GSW", "golden state": "GSW", "warriors": "GSW",
    "houston rockets": "HOU", "houston": "HOU", "rockets": "HOU",
    "indiana pacers": "IND", "indiana": "IND", "pacers": "IND",
    "l.a. clippers": "LAC", "la clippers": "LAC", "los angeles clippers": "LAC", "clippers": "LAC",
    "l.a. lakers": "LAL", "la lakers": "LAL", "los angeles lakers": "LAL", "lakers": "LAL",
    "memphis grizzlies": "MEM", "memphis": "MEM", "grizzlies": "MEM",
    "miami heat": "MIA", "miami": "MIA", "heat": "MIA",
    "milwaukee bucks": "MIL", "milwaukee": "MIL", "bucks": "MIL",
    "minnesota timberwolves": "MIN", "minnesota": "MIN", "timberwolves": "MIN", "wolves": "MIN",
    "new orleans pelicans": "NOP", "new orleans": "NOP", "pelicans": "NOP",
    "new york knicks": "NYK", "new york": "NYK", "knicks": "NYK",
    "oklahoma city thunder": "OKC", "oklahoma city": "OKC", "thunder": "OKC",
    "orlando magic": "ORL", "orlando": "ORL", "magic": "ORL",
    "philadelphia 76ers": "PHI", "philadelphia": "PHI", "76ers": "PHI", "sixers": "PHI",
    "phoenix suns": "PHX", "phoenix": "PHX", "suns": "PHX",
    "portland trail blazers": "POR", "portland": "POR", "trail blazers": "POR", "blazers": "POR",
    "sacramento kings": "SAC", "sacramento": "SAC", "kings": "SAC",
    "san antonio spurs": "SAS", "san antonio": "SAS", "spurs": "SAS",
    "toronto raptors": "TOR", "toronto": "TOR", "raptors": "TOR",
    "utah jazz": "UTA", "utah": "UTA", "jazz": "UTA",
    "washington wizards": "WAS", "washington": "WAS", "wizards": "WAS",
}

TRICODE_DISPLAY = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "LA Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}

RUMOR_RE = re.compile(
    r"\b(reportedly|expected\s+to|plans\s+to|rumor(?:s|ed)?|sources?\s+say|"
    r"likely\s+to|interested\s+in|exploring|targeting|considering|working\s+on|"
    r"close\s+to|believed\s+to|could\s+be|might\s+be|per\s+reports?)\b",
    re.IGNORECASE,
)

GLEAGUE_RE = re.compile(
    r"(?:\bg[\s\-]?league\b|\bnbagl\b|\baffiliate\b|"
    r"\bassigned\b.{0,80}\b(?:to\s+the\s+g|g[\s\-]?league|affiliate)|"
    r"\brecalled\b.{0,80}\b(?:from\s+the\s+g|g[\s\-]?league|affiliate)|"
    r"\btransferred\b.{0,80}\b(?:g[\s\-]?league|affiliate))",
    re.IGNORECASE,
)

TX_VERB_SPLIT_RE = re.compile(
    r"\.\s+(?=(?:Acquired|Traded|Signed|Re-signed|Extended|Waived|Released|"
    r"Claimed|Converted|Exercised|Declined|Fired|Hired|Named|Promoted|"
    r"Resigned|Assigned|Recalled|Transferred|Agreed\s+to\s+a\s+buyout|"
    r"Activated|Placed|Removed|Suspended)\b)"
)

POS_PREFIX_RE = re.compile(
    r"^(?:PG|SG|SF|PF|C|G|F)(?:[-/](?:PG|SG|SF|PF|C|G|F))*s?\s+",
)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}

BADGE_LABELS = {
    "trade": "TRASPASO",
    "sign": "FICHAJE",
    "extend": "RENOVACIÓN",
    "waive": "CORTE",
    "claim": "RECLAMACIÓN",
    "coach": "BANQUILLO",
    "compound": "OFICIAL",
    "other": "OFICIAL",
}


def _norm_tri(raw: str) -> str:
    k = (raw or "").strip().upper()
    return TRICODE_MAP.get(k, k)


def _slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def _fmt_date_es(iso_date: str) -> str:
    y, m, d = iso_date[:10].split("-")
    return f"{int(d)} {MESES_CORTO[int(m)]} {y}"


def _host_allowed(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    return host in ALLOWED_SOURCE_HOSTS


def _team_from_text(text: str) -> str:
    s = re.sub(r"^(?:the)\s+", "", (text or "").strip().rstrip(".,;:")).lower()
    if s in TEAM_NAME_TO_TRICODE:
        return TEAM_NAME_TO_TRICODE[s]
    for name in sorted(TEAM_NAME_TO_TRICODE, key=len, reverse=True):
        if name in s:
            return TEAM_NAME_TO_TRICODE[name]
    return ""


def _translate_asset_es(raw_item: str) -> tuple[str, bool]:
    item = (raw_item or "").strip().rstrip(".,;")
    if not item:
        return "", False
    low = item.lower()
    if "cash consideration" in low:
        return "compensación económica", False
    if "draft consideration" in low:
        return "compensación de draft", False
    if "first-round pick swap" in low or "1st-round pick swap" in low:
        return "intercambio de rondas 1", False
    if "second-round pick swap" in low or "2nd-round pick swap" in low:
        return "intercambio de rondas 2", False
    if "first-round pick" in low or "1st-round pick" in low:
        prefix = "futura " if "future" in low else ""
        return f"{prefix}ronda 1 del draft", False
    if "second-round pick" in low or "2nd-round pick" in low:
        prefix = "futura " if "future" in low else ""
        return f"{prefix}ronda 2 del draft", False
    if "draft rights" in low:
        target = re.sub(r"^.*?draft rights to\s+", "", item, flags=re.I)
        return f"derechos de draft ({target})", False
    if re.search(r"\bpick(?:s)?\b", low):
        return item, False

    cleaned = POS_PREFIX_RE.sub("", item).strip()
    if not cleaned:
        return item, False
    is_player = bool(re.match(r"^[A-ZÁÉÍÓÚÑ][A-Za-zÀ-ÿ'’\-\.]+(?:\s+[A-Za-zÀ-ÿ'’\-\.]+){0,4}$", cleaned))
    return cleaned, is_player


def _split_assets(chunk: str) -> list[str]:
    if not chunk:
        return []
    txt = chunk.strip().rstrip(".")
    txt = re.sub(r",\s+and\s+", ", ", txt, flags=re.I)
    txt = re.sub(r"\s+and\s+", ", ", txt, flags=re.I)
    return [p.strip() for p in txt.split(",") if p.strip()]


def _contract_detail_es(sentence: str) -> str:
    low = sentence.lower()
    if "two-way" in low:
        return "contrato dual two-way"
    if "10-day" in low:
        return "contrato de 10 días"
    if "rest-of-season" in low:
        return "contrato hasta fin de temporada"
    if "exhibit 10" in low:
        return "contrato Exhibit 10"
    if "multi-year" in low or "multiyear" in low:
        return "contrato multianual"
    if "extension" in low:
        return "extensión de contrato"
    if "standard" in low and "contract" in low:
        return "contrato estándar NBA"
    if "contract" in low:
        return "contrato confirmado"
    return ""


def _parse_single_clause(clause: str, team_tri: str) -> dict[str, Any]:
    s = clause.strip()
    s_clean = s[:-1].strip() if s.endswith(".") else s

    # 1) Traspaso
    m_tr = re.match(
        r"^Acquired\s+(.+?)\s+from\s+(?:the\s+)?(.+?)(?:\s+(?:in exchange )?for\s+(.+))?$",
        s_clean,
        re.IGNORECASE,
    )
    if m_tr:
        in_raw, other_raw, out_raw = m_tr.group(1), m_tr.group(2), m_tr.group(3) or ""
        other_tri = _team_from_text(other_raw)
        in_items = [_translate_asset_es(x) for x in _split_assets(in_raw)]
        out_items = [_translate_asset_es(x) for x in _split_assets(out_raw)] if out_raw else []
        in_list = [t for t, _ in in_items if t]
        out_list = [t for t, _ in out_items if t]
        other_lbl = other_tri or other_raw.strip()

        candidates: list[dict[str, str]] = []
        for t, is_p in in_items:
            if is_p and _slug(t):
                candidates.append({"name": t, "slug": _slug(t), "role": "in", "role_label": f"LLEGA A {team_tri}", "team_dest": team_tri})
        for t, is_p in out_items:
            if is_p and _slug(t):
                lbl = f"LLEGA A {other_tri}" if other_tri else f"SALE DE {team_tri}"
                candidates.append({"name": t, "slug": _slug(t), "role": "out", "role_label": lbl, "team_dest": other_tri or ""})

        players = sorted({c["slug"] for c in candidates})
        in_txt = ", ".join(in_list)
        out_txt = ", ".join(out_list)
        if out_txt:
            summary_es = f"{team_tri} recibe a {in_txt} desde {other_lbl} a cambio de {out_txt}."
        else:
            summary_es = f"{team_tri} recibe a {in_txt} desde {other_lbl}."
        return {
            "kind": "trade",
            "team": team_tri,
            "other_team": other_tri,
            "in_assets": in_list,
            "out_assets": out_list,
            "players": players,
            "player_candidates": candidates,
            "detail_es": "",
            "summary_es": summary_es,
            "raw": s,
        }

    # 2) Corte
    m_wv = re.match(r"^(?:Waived|Released)\s+(.+)$", s_clean, re.IGNORECASE)
    if m_wv:
        name, is_p = _translate_asset_es(m_wv.group(1))
        cands = [{"name": name, "slug": _slug(name), "role": "waive", "role_label": f"CORTADO POR {team_tri}", "team_dest": ""}] if is_p else []
        return {
            "kind": "waive",
            "team": team_tri,
            "other_team": "",
            "in_assets": [],
            "out_assets": [name] if name else [],
            "players": [_slug(name)] if is_p else [],
            "player_candidates": cands,
            "detail_es": "",
            "summary_es": f"{team_tri} corta a {name}.",
            "raw": s,
        }

    # 3) Fichaje / renovación / conversión
    m_sg = re.match(
        r"^(Signed|Re-signed|Extended|Converted)\s+(.+?)(?:\s+to\s+(?:a|an)\s+(.+))?$",
        s_clean,
        re.IGNORECASE,
    )
    if m_sg:
        verb = m_sg.group(1).lower()
        name, is_p = _translate_asset_es(m_sg.group(2))
        detail = _contract_detail_es(s_clean)
        kind = "extend" if verb in ("re-signed", "extended") or "extension" in s_clean.lower() else "sign"
        if kind == "extend":
            msg = f"{team_tri} renueva a {name}"
            rlbl = f"RENUEVA CON {team_tri}"
        elif verb == "converted":
            msg = f"{team_tri} convierte el contrato de {name}"
            rlbl = f"CONTRATO EN {team_tri}"
        else:
            msg = f"{team_tri} ficha a {name}"
            rlbl = f"FICHA POR {team_tri}"
        if detail:
            msg += f" ({detail})"
        cands = [{"name": name, "slug": _slug(name), "role": kind, "role_label": rlbl, "team_dest": team_tri}] if is_p else []
        return {
            "kind": kind,
            "team": team_tri,
            "other_team": "",
            "in_assets": [name] if name else [],
            "out_assets": [],
            "players": [_slug(name)] if is_p else [],
            "player_candidates": cands,
            "detail_es": detail,
            "summary_es": msg + ".",
            "raw": s,
        }

    # 4) Reclamación en waivers
    m_cl = re.match(r"^Claimed\s+(.+?)(?:\s+off\s+waivers)?$", s_clean, re.IGNORECASE)
    if m_cl:
        name, is_p = _translate_asset_es(m_cl.group(1))
        cands = [{"name": name, "slug": _slug(name), "role": "claim", "role_label": f"LLEGA A {team_tri}", "team_dest": team_tri}] if is_p else []
        return {
            "kind": "claim",
            "team": team_tri,
            "other_team": "",
            "in_assets": [name] if name else [],
            "out_assets": [],
            "players": [_slug(name)] if is_p else [],
            "player_candidates": cands,
            "detail_es": "reclamación en waivers",
            "summary_es": f"{team_tri} reclama a {name} en waivers.",
            "raw": s,
        }

    # 5) Banquillo
    m_co = re.match(
        r"^(Fired|Hired|Named|Promoted|Parted ways with|Resigned)\s+(?:head coach|interim head coach)?\s*(.+?)(?:\s+as\s+.+)?$",
        s_clean,
        re.IGNORECASE,
    )
    if m_co and ("coach" in s_clean.lower() or m_co.group(1).lower() in ("fired", "hired")):
        verb = m_co.group(1).lower()
        person = re.sub(r"\s+head coach$", "", m_co.group(2).strip().rstrip("."), flags=re.I).strip()
        if verb == "fired":
            msg, det = f"{team_tri} destituye al entrenador {person}.", "destitución en el banquillo"
        elif verb in ("hired", "named"):
            msg, det = f"{team_tri} nombra a {person} en el banquillo.", "nombramiento en el banquillo"
        elif verb == "promoted":
            msg, det = f"{team_tri} asciende a {person} en el banquillo.", "ascenso en el banquillo"
        else:
            msg, det = f"{team_tri} cierra la etapa de {person} en el banquillo.", "cambio en el banquillo"
        return {
            "kind": "coach",
            "team": team_tri,
            "other_team": "",
            "in_assets": [person] if verb in ("hired", "named", "promoted") else [],
            "out_assets": [person] if verb not in ("hired", "named", "promoted") else [],
            "players": [_slug(person)] if person else [],
            "player_candidates": [],
            "detail_es": det,
            "summary_es": msg,
            "raw": s,
        }

    return {
        "kind": "other",
        "team": team_tri,
        "other_team": "",
        "in_assets": [],
        "out_assets": [],
        "players": [],
        "player_candidates": [],
        "detail_es": "",
        "summary_es": f"{team_tri}: movimiento oficial registrado ({s_clean}).",
        "raw": s,
    }


def _canonical_fingerprint(event: dict[str, Any]) -> str:
    kind = event["kind"]
    if kind == "trade" and event.get("other_team"):
        pair = sorted({event["team"], event["other_team"]})
        players = sorted(event.get("all_players") or [])
        key = f"trade|{'-'.join(pair)}|{'|'.join(players)}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]

    parts = []
    for act in event["actions"]:
        ps = "|".join(sorted(act.get("players") or []))
        parts.append(f"{act['kind']}:{act['team']}:{ps}")
    parts.sort()
    key = "|".join(parts) if parts else _slug(event["raw_description"])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]


def _parse_tx_record(row: dict[str, Any], source_url: str, fetched_at_utc: str) -> tuple[dict[str, Any] | None, str]:
    raw_desc = " ".join(str(row.get("description") or "").split()).strip()
    if not raw_desc:
        return None, "empty"
    if not _host_allowed(source_url):
        return None, "disallowed_host"
    if RUMOR_RE.search(raw_desc):
        return None, "rumor_filtered"

    clauses = [c.strip() for c in TX_VERB_SPLIT_RE.split(raw_desc) if c.strip()]
    kept_clauses = [c for c in clauses if not GLEAGUE_RE.search(c)]
    if not kept_clauses:
        return None, "gleague_filtered"

    team_raw = (row.get("team") or {}).get("abbreviation") or ""
    team_tri = _norm_tri(str(team_raw))
    if not team_tri:
        return None, "missing_team"

    raw_dt = str(row.get("date") or "").strip()
    tx_date = raw_dt[:10]
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", tx_date):
        return None, "bad_date"

    actions = [_parse_single_clause(c, team_tri) for c in kept_clauses]
    kinds = sorted({a["kind"] for a in actions})
    if len(actions) == 1:
        ev_kind = actions[0]["kind"]
    elif "trade" in kinds:
        ev_kind = "trade"
    else:
        ev_kind = "compound"

    other_team = next((a["other_team"] for a in actions if a.get("other_team")), "")
    all_players = sorted({p for a in actions for p in (a.get("players") or []) if p})
    clean_desc = " ".join(c if c.endswith(".") else c + "." for c in kept_clauses)

    sha_basis = f"{tx_date}|{team_tri}|{raw_desc}"
    raw_sha = hashlib.sha256(sha_basis.encode("utf-8")).hexdigest()

    teams_involved = [team_tri]
    if other_team and other_team != team_tri:
        teams_involved.append(other_team)

    ev = {
        "tx_date": tx_date,
        "raw_date": raw_dt,
        "display_date_es": _fmt_date_es(tx_date),
        "kind": ev_kind,
        "badge_es": BADGE_LABELS.get(ev_kind, "OFICIAL"),
        "team": team_tri,
        "team_name": TRICODE_DISPLAY.get(team_tri, team_tri),
        "other_team": other_team,
        "other_team_name": TRICODE_DISPLAY.get(other_team, other_team) if other_team else "",
        "teams_involved": teams_involved,
        "actions": actions,
        "all_players": all_players,
        "summary_es": " ".join(a["summary_es"] for a in actions),
        "raw_description": clean_desc,
        "source_name": SOURCE_NAME,
        "source_url": source_url,
        "fetched_at_utc": fetched_at_utc,
        "raw_sha256": raw_sha,
    }
    ev["canonical_id"] = _canonical_fingerprint(ev)
    return ev, "ok"


def _event_richness(ev: dict[str, Any]) -> tuple[int, int, str]:
    has_detail = sum(1 for a in ev["actions"] if a.get("detail_es"))
    return (has_detail, len(ev.get("raw_description") or ""), ev.get("tx_date") or "")


def deduplicate_events(events: list[dict[str, Any]], window_days: int = 10) -> tuple[list[dict[str, Any]], int]:
    ordered = sorted(events, key=lambda e: (e["tx_date"], e["canonical_id"]))
    kept: list[dict[str, Any]] = []
    dropped = 0
    for ev in ordered:
        ev_d = date.fromisoformat(ev["tx_date"])
        dup_idx = -1
        for i, k in enumerate(kept):
            if k["canonical_id"] != ev["canonical_id"]:
                continue
            kd = date.fromisoformat(k["tx_date"])
            if abs((ev_d - kd).days) <= window_days:
                dup_idx = i
                break
        if dup_idx >= 0:
            dropped += 1
            if _event_richness(ev) > _event_richness(kept[dup_idx]):
                kept[dup_idx] = ev
        else:
            kept.append(ev)
    kept.sort(key=lambda e: (e["tx_date"], e["canonical_id"]), reverse=True)
    return kept, dropped


# ------------------------------------------------------------------
# Selector determinista del mejor jugador + headshot transparente ESPN
# ------------------------------------------------------------------
def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _lookup_espn_nba_athlete(name: str, session: requests.Session) -> dict[str, Any] | None:
    target_slug = _slug(name)
    if not target_slug:
        return None
    try:
        url = ESPN_SEARCH_URL.format(q=quote_plus(name))
        r = session.get(url, timeout=10)
        if r.status_code != 200:
            return None
        data = r.json()
    except Exception:
        return None

    best_item: dict[str, Any] | None = None
    best_sim = 0.0
    for group in data.get("results") or []:
        if group.get("type") != "player":
            continue
        for c in group.get("contents") or []:
            uid = str(c.get("uid") or "")
            # Exige exactamente NBA (sport 40, league 46)
            m = re.search(r"s:40~l:46~a:(\d+)", uid)
            if not m:
                continue
            disp = str(c.get("displayName") or c.get("title") or "").strip()
            disp_slug = _slug(disp)
            sim = difflib.SequenceMatcher(None, target_slug, disp_slug).ratio()
            # Protege contra homónimos por apellido distinto
            t_last = target_slug.split()[-1]
            d_last = disp_slug.split()[-1] if disp_slug else ""
            last_sim = difflib.SequenceMatcher(None, t_last, d_last).ratio()
            if sim >= 0.78 and last_sim >= 0.75 and sim > best_sim:
                best_sim = sim
                best_item = {
                    "espn_id": m.group(1),
                    "display_name": disp or name,
                    "similarity": round(sim, 3),
                }
    return best_item


def _fetch_athlete_stats_score(espn_id: str, session: requests.Session) -> tuple[float, dict[str, Any]]:
    try:
        r = session.get(ESPN_OVERVIEW_URL.format(aid=espn_id), timeout=10)
        if r.status_code != 200:
            return 0.0, {}
        st = (r.json().get("statistics") or {})
    except Exception:
        return 0.0, {}
    title = str(st.get("displayName") or "").strip()
    labels = [str(x).upper() for x in (st.get("labels") or [])]
    splits = st.get("splits") or []
    reg = next((sp for sp in splits if "regular" in str(sp.get("displayName") or "").lower() and "career" not in str(sp.get("displayName") or "").lower()), splits[0] if splits else None)
    vals = (reg or {}).get("stats") or []
    if not reg or not labels or len(vals) != len(labels):
        return 0.0, {}
    row = dict(zip(labels, vals))
    gp = int(round(_safe_float(row.get("GP"))))
    pts, reb, ast, stl, blk = (_safe_float(row.get(k)) for k in ("PTS", "REB", "AST", "STL", "BLK"))
    if gp <= 0:
        return 0.0, {}
    sp_name = str(reg.get("displayName") or "").strip()
    comb = f"{title} {sp_name}".lower()
    ms = re.search(r"(20\d{2}-\d{2})", comb)
    if "career" in comb or gp > 82:
        scope, stag, lbl = "career", "", f"{pts:.1f} PTS · {reb:.1f} REB · {ast:.1f} AST ({gp} PJ carrera)"
    elif ms:
        scope, stag, lbl = "season", ms.group(1), f"{pts:.1f} PTS · {reb:.1f} REB · {ast:.1f} AST ({gp} PJ · {ms.group(1)})"
    else:
        scope, stag, lbl = "unknown", "", f"{pts:.1f} PTS · {reb:.1f} REB · {ast:.1f} AST ({gp} PJ)"
    score = round((pts + 1.2 * reb + 1.5 * ast + 2.0 * (stl + blk)) * (0.6 + 0.4 * min(1.0, gp / 10.0)), 2)
    return score, {"gp": gp, "pts": round(pts, 1), "reb": round(reb, 1), "ast": round(ast, 1), "stl": round(stl, 1), "blk": round(blk, 1), "score": score, "scope": scope, "season_tag": stag, "source_title": title, "source_split": sp_name, "label_es": lbl}

def _download_espn_headshot(espn_id: str, session: requests.Session) -> Path | None:
    OFICIAL_HEADSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OFICIAL_HEADSHOTS_DIR / f"{espn_id}.png"
    if out_path.is_file() and out_path.stat().st_size > 4000:
        return out_path
    try:
        r = session.get(ESPN_HEADSHOT_URL.format(aid=espn_id), timeout=12)
        ctype = (r.headers.get("Content-Type") or "").lower()
        if r.status_code == 200 and ctype.startswith("image/") and len(r.content) > 4000:
            out_path.write_bytes(r.content)
            return out_path
    except Exception:
        return None
    return None


def resolve_hero_player(event: dict[str, Any], fetch_media: bool = True) -> dict[str, Any] | None:
    candidates: list[dict[str, str]] = []
    seen_slugs: set[str] = set()
    for act in event.get("actions") or []:
        for c in act.get("player_candidates") or []:
            sl = c.get("slug") or ""
            if sl and sl not in seen_slugs:
                seen_slugs.add(sl)
                candidates.append(c)
    if not candidates:
        return None

    if not fetch_media:
        c0 = candidates[0]
        return {
            "name": c0["name"],
            "role": c0["role"],
            "role_label": c0["role_label"],
            "team_dest": c0["team_dest"],
            "espn_id": "",
            "headshot_file": "",
            "stats": {},
            "impact_score": 0.0,
        }

    session = requests.Session()
    session.headers.update(HEADERS)
    scored: list[dict[str, Any]] = []

    for idx, c in enumerate(candidates[:8]):
        ath = _lookup_espn_nba_athlete(c["name"], session)
        if ath:
            from sports.nba.player_library import resolve_player_photo
            score, stats = _fetch_athlete_stats_score(ath["espn_id"], session)
            photo = resolve_player_photo(
                name=ath["display_name"],
                team=c.get("team_dest", ""),
                espn_id=ath["espn_id"],
                session=session,
            )
            hs_path = photo.get("path") or _download_espn_headshot(ath["espn_id"], session)
            has_hs = 1 if hs_path else 0
            # Prioriza entradas en traspasos/altas frente a cortes en caso de empate exacto
            role_bonus = 0.1 if c["role"] in ("in", "sign", "extend", "claim") else 0.0
            scored.append({
                "name": ath["display_name"],
                "raw_name": c["name"],
                "role": c["role"],
                "role_label": c["role_label"],
                "team_dest": c["team_dest"],
                "espn_id": ath["espn_id"],
                "headshot_file": str(hs_path) if hs_path else "",
                "stats": stats,
                "impact_score": score,
                "_sort_key": (has_hs, score + role_bonus, -idx),
            })
        else:
            scored.append({
                "name": c["name"],
                "raw_name": c["name"],
                "role": c["role"],
                "role_label": c["role_label"],
                "team_dest": c["team_dest"],
                "espn_id": "",
                "headshot_file": "",
                "stats": {},
                "impact_score": 0.0,
                "_sort_key": (0, 0.0, -idx),
            })
        time.sleep(0.12)

    scored.sort(key=lambda x: x["_sort_key"], reverse=True)
    best = scored[0]
    best.pop("_sort_key", None)
    return best


# ------------------------------------------------------------------
# Fetch, estado y escritura (1 evento = 1 bundle_id)
# ------------------------------------------------------------------
def fetch_raw_transactions(limit: int = 80, timeout: int = 20) -> tuple[list[dict[str, Any]], str, str]:
    url = ESPN_TX_URL.format(limit=max(10, min(limit, 150)))
    fetched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    r = requests.get(url, headers=HEADERS, timeout=timeout)
    r.raise_for_status()
    data = r.json()
    txs = data.get("transactions")
    if not isinstance(txs, list):
        raise ValueError("La respuesta de transacciones no contiene una lista 'transactions'.")
    return txs, url, fetched_at


def _load_seen(path: Path = STATE_PATH) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        seen = d.get("seen") if isinstance(d, dict) else {}
        return {str(k): str(v) for k, v in seen.items()} if isinstance(seen, dict) else {}
    except Exception:
        return {}


def _save_seen(seen: dict[str, str], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "count": len(seen),
        "seen": dict(sorted(seen.items())),
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _resolve_bundle_id(base_date: str, canonical_id: str, nba_root: Path) -> str:
    oficial_root = nba_root / "_oficial"
    if oficial_root.is_dir():
        for d in sorted(oficial_root.glob(f"{base_date}-*")):
            jf = d / "oficial.json"
            if jf.is_file():
                try:
                    existing = json.loads(jf.read_text(encoding="utf-8"))
                    evs = existing.get("events") or []
                    if evs and evs[0].get("canonical_id") == canonical_id:
                        return d.name
                except Exception:
                    continue
    idx = 1
    while (oficial_root / f"{base_date}-{idx:02d}").exists():
        idx += 1
    return f"{base_date}-{idx:02d}"


def _build_headline(ev: dict[str, Any], hero: dict[str, Any] | None) -> str:
    if ev["kind"] == "trade" and ev.get("other_team"):
        return f"Traspaso oficial: {ev['team']} ⇄ {ev['other_team']}"
    if ev["kind"] == "coach":
        return f"Banquillo oficial en {ev['team']}"
    name = (hero or {}).get("name") or ""
    if ev["kind"] == "waive":
        return f"{ev['team']} corta a {name}" if name else f"Corte oficial en {ev['team']}"
    if ev["kind"] == "extend":
        return f"{ev['team']} renueva a {name}" if name else f"Renovación oficial en {ev['team']}"
    if ev["kind"] == "sign":
        return f"{ev['team']} ficha a {name}" if name else f"Fichaje oficial en {ev['team']}"
    return f"Movimiento oficial en {ev['team']}"


def _build_qa(ev: dict[str, Any], stats: dict[str, int], headline: str, note: str) -> dict[str, Any]:
    hosts_ok = _host_allowed(ev.get("source_url", ""))
    no_rumor = not RUMOR_RE.search(ev.get("raw_description", ""))
    no_gleague = not GLEAGUE_RE.search(ev.get("raw_description", ""))
    hash_ok = bool(re.fullmatch(r"[0-9a-f]{64}", ev.get("raw_sha256", "")))

    lint_txt = f"{headline} {note} {ev.get('summary_es', '')}"
    lint_res = lint_text(lint_txt, label="oficial", is_social=True)
    if isinstance(lint_res, dict):
        lint_ok = bool(lint_res.get("passed", len(lint_res.get("errors", [])) == 0))
        lint_info: Any = lint_res
    else:
        lint_ok = bool(getattr(lint_res, "passed", True))
        lint_info = {"repr": repr(lint_res)}

    checks = {
        "source_host_allowed": hosts_ok,
        "no_rumor_language": no_rumor,
        "no_gleague": no_gleague,
        "dedup_sha256_ok": hash_ok,
        "lint_ok": lint_ok,
        "events_non_empty": True,
    }
    return {
        "all_passed": all(checks.values()),
        "checks": checks,
        "stats": stats,
        "lint": lint_info,
    }


def _write_bundle(
    events: list[dict[str, Any]], stats: dict[str, int], nba_root: Path, fetch_media: bool = True
) -> tuple[str, Path, dict[str, Any]]:
    import hashlib

    kind_rank = {"trade": 0, "coach": 1, "sign": 2, "compound": 3, "waive": 4}
    enriched: list[dict[str, Any]] = []
    for ev in events:
        hero = resolve_hero_player(ev, fetch_media=fetch_media)
        ev_dlabel = _fmt_date_es(ev["tx_date"])
        ev_hl = _build_headline(ev, hero)
        ev_note = f"{ev['summary_es']} Confirmado en el registro de transacciones ({SOURCE_NAME}, {ev_dlabel})."
        ev_out = dict(ev)
        ev_out["hero_player"] = hero
        ev_out["headline"] = ev_hl
        ev_out["display_date_es"] = ev_dlabel
        enriched.append({
            "ev": ev,
            "ev_out": ev_out,
            "hero": hero,
            "display_date": ev_dlabel,
            "headline": ev_hl,
            "note": ev_note,
        })

    if len(enriched) > 1:
        enriched.sort(
            key=lambda x: (
                kind_rank.get(str(x["ev"].get("kind") or ""), 5),
                0 if (x["hero"] or {}).get("headshot_file") else 1,
                -float(((x["hero"] or {}).get("stats") or {}).get("score") or 0.0),
                -date.fromisoformat(x["ev"]["tx_date"]).toordinal(),
                x["ev"]["canonical_id"],
            )
        )

    lead = enriched[0]
    hero = lead["hero"]
    if len(enriched) == 1:
        date_iso = lead["ev"]["tx_date"]
        display_date = lead["display_date"]
        bundle_id = _resolve_bundle_id(date_iso, lead["ev"]["canonical_id"], nba_root)
        headline = lead["headline"]
        note = lead["note"]
        qa = _build_qa(lead["ev"], stats, headline, note)
        qa["bundle_id"] = bundle_id
    else:
        dates = sorted({x["ev"]["tx_date"] for x in enriched})
        date_iso = dates[-1]
        display_date = (
            _fmt_date_es(date_iso)
            if len(dates) == 1
            else f"{_fmt_date_es(dates[0])} – {_fmt_date_es(date_iso)}"
        )
        combo_seed = "|".join(sorted(x["ev"]["canonical_id"] for x in enriched))
        combo_id = hashlib.sha256(combo_seed.encode("utf-8")).hexdigest()[:24]
        bundle_id = _resolve_bundle_id(date_iso, combo_id, nba_root)
        headline = f"{len(enriched)} movimientos oficiales NBA"
        summaries = " ".join(x["ev"]["summary_es"] for x in enriched)
        note = f"{summaries} Confirmado en el registro de transacciones ({SOURCE_NAME}, {display_date})."
        per_event_qa: list[dict[str, Any]] = []
        all_ok = True
        for x in enriched:
            q_i = _build_qa(x["ev"], stats, x["headline"], x["note"])
            ok_i = bool(q_i["all_passed"])
            if not ok_i:
                all_ok = False
            per_event_qa.append({
                "canonical_id": x["ev"]["canonical_id"],
                "all_passed": ok_i,
                "lint": q_i.get("lint"),
                "checks": q_i.get("checks"),
            })
        qa = {
            "bundle_id": bundle_id,
            "all_passed": all_ok,
            "events_count": len(enriched),
            "lint": per_event_qa[0]["lint"] if per_event_qa else None,
            "per_event": per_event_qa,
        }

    payload = {
        "brand": "El Acta",
        "sport": "nba",
        "slot": "oficial",
        "triggered": True,
        "bundle_id": bundle_id,
        "date": date_iso,
        "display_date_es": display_date,
        "source_name": SOURCE_NAME,
        "headline": headline,
        "note": note,
        "hero_player": hero,
        "events_count": len(enriched),
        "events": [x["ev_out"] for x in enriched],
        "qa_passed": qa["all_passed"],
    }

    out_dir = nba_root / "_oficial" / bundle_id
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "oficial.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "qa_report.json").write_text(
        json.dumps(qa, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    if len(enriched) == 1:
        ev0 = lead["ev"]
        lines = [
            f"EL ACTA · {ev0['badge_es']} OFICIAL ({display_date})",
            headline,
            "",
            ev0["summary_es"],
        ]
        if hero and (hero.get("stats") or {}).get("label_es"):
            lines.append(f"Foto: {hero['name']} ({hero['stats']['label_es']})")
    else:
        lines = [
            f"EL ACTA · {len(enriched)} MOVIMIENTOS OFICIALES ({display_date})",
            headline,
            "",
        ]
        for idx, x in enumerate(enriched, 1):
            ev_i = x["ev"]
            h_i = x["hero"]
            lines.append(f"{idx}. [{ev_i['badge_es']}] {ev_i['summary_es']}")
            if h_i and (h_i.get("stats") or {}).get("label_es"):
                lines.append(f"   Foto: {h_i['name']} ({h_i['stats']['label_es']})")
    lines.extend(["", f"Fuente: {SOURCE_NAME} · Solo movimientos confirmados, sin rumores."])
    (out_dir / "oficial.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return bundle_id, out_dir, qa


def run_oficial(
    target_date: str | None = None,
    limit: int = 80,
    max_age_days: int = 2,
    bootstrap: bool = False,
    no_state: bool = False,
    update_state: bool = True,
    fetch_media: bool = True,
    nba_root: Path | None = None,
    state_path: Path = STATE_PATH,
) -> dict[str, Any]:
    root = nba_root or (CONTENT_DIR / "nba")
    raw_rows, source_url, fetched_at = fetch_raw_transactions(limit=limit)

    stats = {
        "raw_total": len(raw_rows),
        "gleague_filtered": 0,
        "rumor_filtered": 0,
        "invalid_filtered": 0,
        "dedup_dropped": 0,
        "parsed_ok": 0,
    }
    parsed: list[dict[str, Any]] = []
    for row in raw_rows:
        ev, reason = _parse_tx_record(row, source_url, fetched_at)
        if ev is not None:
            parsed.append(ev)
        elif reason == "gleague_filtered":
            stats["gleague_filtered"] += 1
        elif reason == "rumor_filtered":
            stats["rumor_filtered"] += 1
        else:
            stats["invalid_filtered"] += 1

    deduped, dropped = deduplicate_events(parsed, window_days=10)
    stats["dedup_dropped"] = dropped
    stats["parsed_ok"] = len(deduped)

    if bootstrap:
        seen = _load_seen(state_path)
        for ev in deduped:
            seen[ev["canonical_id"]] = ev["tx_date"]
        if update_state and not no_state:
            _save_seen(seen, state_path)
        return {
            "mode": "bootstrap",
            "triggered": False,
            "seeded_total": len(seen),
            "bundle_ids": [],
            "stats": stats,
        }

    if target_date:
        selected = [e for e in deduped if e["tx_date"] == target_date]
        selected.sort(key=lambda e: (0 if e["kind"] == "trade" else 1, e["canonical_id"]))
        mode = "date"
    else:
        seen = {} if no_state else _load_seen(state_path)
        cutoff = datetime.now(timezone.utc).date() - timedelta(days=max_age_days)
        selected = [
            ev for ev in deduped
            if ev["canonical_id"] not in seen and date.fromisoformat(ev["tx_date"]) >= cutoff
        ]
        # Más antiguo primero para mantener orden cronológico de publicación; máx 8/corrida
        selected.sort(key=lambda e: (e["tx_date"], e["canonical_id"]))
        selected = selected[:8]
        mode = "auto"

    if not selected:
        return {
            "mode": mode,
            "date": target_date or "",
            "triggered": False,
            "bundle_id": "",
            "bundle_ids": [],
            "bundles": [],
            "events": 0,
            "stats": stats,
        }

    seen_for_save = {} if (no_state or target_date) else _load_seen(state_path)
    bid, out_dir, qa = _write_bundle(selected, stats, root, fetch_media=fetch_media)
    all_qa_ok = bool(qa["all_passed"])
    payload = json.loads((out_dir / "oficial.json").read_text(encoding="utf-8"))
    if mode == "auto" and not no_state:
        per_ev = qa.get("per_event")
        if per_ev:
            passed_ids = {x["canonical_id"] for x in per_ev if x.get("all_passed")}
        else:
            passed_ids = {ev["canonical_id"] for ev in selected} if all_qa_ok else set()
        for ev in selected:
            if ev["canonical_id"] in passed_ids:
                seen_for_save[ev["canonical_id"]] = ev["tx_date"]

    hero_info = payload.get("hero_player")
    ev_list = payload.get("events") or selected
    lead_ev = ev_list[0]
    teams_all: list[str] = []
    for ev in ev_list:
        for t in (ev.get("teams_involved") or []):
            if t and t not in teams_all:
                teams_all.append(t)

    bundles = [{
        "bundle_id": bid,
        "date": payload["date"],
        "kind": lead_ev["kind"] if len(selected) == 1 else "multi",
        "badge_es": lead_ev["badge_es"] if len(selected) == 1 else f"{len(selected)} OFICIALES",
        "teams": teams_all,
        "hero_name": (hero_info or {}).get("name") or "",
        "hero_has_photo": bool((hero_info or {}).get("headshot_file")),
        "hero_stats": ((hero_info or {}).get("stats") or {}).get("label_es") or "",
        "qa_passed": all_qa_ok,
        "lint_score": (qa.get("lint") or {}).get("score"),
        "out_dir": str(out_dir),
    }]

    if mode == "auto" and update_state and not no_state:
        for ev in deduped:
            if ev["canonical_id"] not in seen_for_save:
                # Marca solo los antiguos ya fuera de ventana para no dejar pendientes eternos
                if date.fromisoformat(ev["tx_date"]) < (datetime.now(timezone.utc).date() - timedelta(days=max_age_days)):
                    seen_for_save[ev["canonical_id"]] = ev["tx_date"]
        _save_seen(seen_for_save, state_path)

    return {
        "mode": mode,
        "date": target_date or "",
        "triggered": True,
        "bundle_id": bid,
        "bundle_ids": [bid],
        "events": len(selected),
        "qa_passed": all_qa_ok,
        "bundles": bundles,
        "stats": stats,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Monitor oficial NBA: 1 publicación por cada movimiento.")
    parser.add_argument("--date", default=None, help="Fecha YYYY-MM-DD concreta para prueba o reproceso.")
    parser.add_argument("--limit", type=int, default=80, help="Máximo de registros recientes a consultar.")
    parser.add_argument("--max-age-days", type=int, default=2, help="Antigüedad máxima en modo automático.")
    parser.add_argument("--bootstrap", action="store_true", help="Siembra el histórico en state/oficial_seen.json sin publicar.")
    parser.add_argument("--no-state", action="store_true", help="No lee ni escribe state/oficial_seen.json.")
    parser.add_argument("--dry-run", action="store_true", help="No actualiza state/oficial_seen.json.")
    parser.add_argument("--no-hero-fetch", action="store_true", help="No consulta ESPN stats/headshots (modo offline).")
    parser.add_argument("--github-output", default=None, help="Ruta opcional a GITHUB_OUTPUT.")
    args = parser.parse_args()

    res = run_oficial(
        target_date=args.date,
        limit=args.limit,
        max_age_days=args.max_age_days,
        bootstrap=args.bootstrap,
        no_state=args.no_state,
        update_state=not args.dry_run,
        fetch_media=not args.no_hero_fetch,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))

    if args.github_output:
        gh_p = Path(args.github_output)
        with gh_p.open("a", encoding="utf-8") as fh:
            fh.write(f"triggered={'true' if res.get('triggered') else 'false'}\n")
            fh.write(f"bundle_id={res.get('bundle_id', '')}\n")
            fh.write(f"bundle_ids={' '.join(res.get('bundle_ids') or [])}\n")
            fh.write(f"events={res.get('events', 0)}\n")

    if res.get("triggered") and not res.get("qa_passed", False):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
