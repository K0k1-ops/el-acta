from __future__ import annotations

import json
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import requests

from core.config import NBA_DATA_DIR, TIMEZONE_ES, TIMEZONE_NBA

SCHEDULE_URLS = [
    ("live_cdn", "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2.json"),
    ("live_cdn_v2_1", "https://cdn.nba.com/static/json/staticData/scheduleLeagueV2_1.json"),
]
BOXSCORE_URL = "https://cdn.nba.com/static/json/liveData/boxscore/boxscore_{game_id}.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9,es;q=0.8",
    "Origin": "https://www.nba.com",
    "Referer": "https://www.nba.com/",
    "Sec-Fetch-Dest": "empty",
    "Sec-Fetch-Mode": "cors",
    "Sec-Fetch-Site": "same-site",
}

NBA_HEADERS = {
    "Origin": "https://www.nba.com",
    "Referer": "https://www.nba.com/",
}

try:
    from curl_cffi import requests as _cffi_requests

    SESSION = _cffi_requests.Session(impersonate="chrome")
    SESSION.headers.update(NBA_HEADERS)
    HTTP_CLIENT = "curl_cffi"
except ImportError:
    SESSION = requests.Session()
    SESSION.headers.update(HEADERS)
    HTTP_CLIENT = "requests"

EAST_TEAMS = {
    "ATL", "BOS", "BKN", "CHA", "CHI", "CLE", "DET", "IND",
    "MIA", "MIL", "NYK", "ORL", "PHI", "TOR", "WAS",
}
WEST_TEAMS = {
    "DAL", "DEN", "GSW", "HOU", "LAC", "LAL", "MEM", "MIN",
    "NOP", "OKC", "PHX", "POR", "SAC", "SAS", "UTA",
}


def get_target_slate_date(override: str | None = None) -> date:
    if override:
        return date.fromisoformat(override)
    now_et = datetime.now(ZoneInfo(TIMEZONE_NBA))
    if now_et.hour < 12:
        return now_et.date() - timedelta(days=1)
    return now_et.date()


def _parse_schedule_date(raw: str) -> date | None:
    if not raw:
        return None
    token = raw.split(" ")[0].strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(token, fmt).date()
        except ValueError:
            continue
    return None


def fetch_schedule(timeout: int = 30) -> tuple[dict, str]:
    NBA_DATA_DIR.mkdir(parents=True, exist_ok=True)
    cache_path = NBA_DATA_DIR / "schedule_latest.json"
    last_exc: Exception | None = None

    for source_name, url in SCHEDULE_URLS:
        for attempt in range(2):
            try:
                r = SESSION.get(url, timeout=timeout)
                r.raise_for_status()
                data = r.json()
                cache_path.write_text(json.dumps(data), encoding="utf-8")
                return data, source_name
            except Exception as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(1.0)
                else:
                    print(f"[AVISO] Falló {source_name}: {exc}")

    if cache_path.exists():
        print(f"[AVISO] Usando caché local ({last_exc}).")
        return json.loads(cache_path.read_text(encoding="utf-8")), "cache_fallback"
    raise RuntimeError(f"No se pudo obtener el calendario NBA: {last_exc}")


def get_games_for_date(schedule: dict, target_date: date) -> list[dict]:
    game_dates = schedule.get("leagueSchedule", {}).get("gameDates", [])
    matched: list[dict] = []
    for entry in game_dates:
        d = _parse_schedule_date(entry.get("gameDate", ""))
        if d != target_date:
            continue
        for g in entry.get("games", []):
            gid = str(g.get("gameId", ""))
            if gid.startswith(("001", "003")):
                continue
            matched.append(g)
    return matched


def fetch_boxscore(game_id: str, timeout: int = 20) -> dict | None:
    url = BOXSCORE_URL.format(game_id=game_id)
    for attempt in range(2):
        try:
            r = SESSION.get(url, timeout=timeout)
            r.raise_for_status()
            return r.json().get("game")
        except Exception as exc:
            if attempt == 0:
                time.sleep(1.0)
            else:
                print(f"[AVISO] No se pudo obtener boxscore {game_id}: {exc}")
    return None


def _build_standings_snapshot(completed_games: list[tuple[date, str, dict]]) -> dict[str, list[dict]]:
    records: dict[str, dict] = {}

    def ensure_team(t: dict) -> dict:
        tri = t.get("teamTricode", "")
        if tri not in records:
            records[tri] = {
                "tricode": tri,
                "name": t.get("teamName", tri),
                "city": t.get("teamCity", ""),
                "conf": "East" if tri in EAST_TEAMS else "West",
                "w": 0,
                "l": 0,
                "pts_for": 0,
                "pts_against": 0,
                "history": [],
            }
        return records[tri]

    for _, _, g in completed_games:
        home = g.get("homeTeam", {})
        away = g.get("awayTeam", {})
        h_tri = home.get("teamTricode", "")
        a_tri = away.get("teamTricode", "")
        if h_tri not in (EAST_TEAMS | WEST_TEAMS) or a_tri not in (EAST_TEAMS | WEST_TEAMS):
            continue
        hs = int(home.get("score") or 0)
        as_ = int(away.get("score") or 0)
        if hs == as_:
            continue
        hr = ensure_team(home)
        ar = ensure_team(away)
        hr["pts_for"] += hs
        hr["pts_against"] += as_
        ar["pts_for"] += as_
        ar["pts_against"] += hs
        if hs > as_:
            hr["w"] += 1
            hr["history"].append("W")
            ar["l"] += 1
            ar["history"].append("L")
        else:
            ar["w"] += 1
            ar["history"].append("W")
            hr["l"] += 1
            hr["history"].append("L")

    def finalize_conf(conf_name: str) -> list[dict]:
        rows = [r for r in records.values() if r["conf"] == conf_name]
        for r in rows:
            gp = r["w"] + r["l"]
            r["pct"] = round(r["w"] / gp, 3) if gp else 0.0
            r["diff"] = round((r["pts_for"] - r["pts_against"]) / gp, 1) if gp else 0.0
            last10 = r["history"][-10:]
            r["l10"] = f"{last10.count('W')}-{last10.count('L')}"
            if r["history"]:
                last = r["history"][-1]
                cnt = 0
                for res in reversed(r["history"]):
                    if res == last:
                        cnt += 1
                    else:
                        break
                r["streak"] = f"{last}{cnt}"
            else:
                r["streak"] = "-"
            del r["history"]
        rows.sort(key=lambda x: (-x["pct"], -x["w"], -x["diff"], x["tricode"]))
        leader = rows[0] if rows else None
        for idx, r in enumerate(rows, 1):
            r["rank"] = idx
            if leader:
                gb = ((leader["w"] - r["w"]) + (r["l"] - leader["l"])) / 2.0
                r["gb"] = "—" if gb == 0 else (str(int(gb)) if gb.is_integer() else f"{gb:.1f}")
            else:
                r["gb"] = "—"
        return rows

    return {"east": finalize_conf("East"), "west": finalize_conf("West")}


def compute_standings(schedule: dict, slate_date: date | None = None) -> dict[str, list[dict]]:
    all_completed: list[tuple[date, str, dict]] = []
    for entry in schedule.get("leagueSchedule", {}).get("gameDates", []):
        d = _parse_schedule_date(entry.get("gameDate", ""))
        if not d:
            continue
        for g in entry.get("games", []):
            gid = str(g.get("gameId", ""))
            if not gid.startswith("002") or g.get("gameStatus") != 3:
                continue
            if slate_date is not None and d > slate_date:
                continue
            all_completed.append((d, g.get("gameDateTimeUTC") or d.isoformat(), g))

    all_completed.sort(key=lambda x: (x[0], x[1]))
    current = _build_standings_snapshot(all_completed)

    if slate_date is not None:
        cutoff = slate_date
    elif all_completed:
        cutoff = all_completed[-1][0]
    else:
        cutoff = None

    prev_ranks: dict[str, int] = {}
    if cutoff is not None:
        prev_games = [item for item in all_completed if item[0] < cutoff]
        if prev_games:
            prev = _build_standings_snapshot(prev_games)
            for conf in ("east", "west"):
                for r in prev[conf]:
                    prev_ranks[r["tricode"]] = r["rank"]

    for conf in ("east", "west"):
        for r in current[conf]:
            pr = prev_ranks.get(r["tricode"], r["rank"])
            r["prev_rank"] = pr
            r["rank_delta"] = pr - r["rank"]  # >0 sube, <0 baja, 0 se mantiene

    return current


def get_upcoming_games_cet(schedule: dict, slate_date: date) -> list[dict]:
    next_date = slate_date + timedelta(days=1)
    games = get_games_for_date(schedule, next_date)
    tz_es = ZoneInfo(TIMEZONE_ES)
    out = []
    for g in games:
        utc_raw = g.get("gameDateTimeUTC", "")
        cet_time = "Por confirmar"
        cet_date = next_date.strftime("%d/%m")
        sort_key = utc_raw or "9999"
        if utc_raw:
            try:
                dt_es = datetime.fromisoformat(utc_raw.replace("Z", "+00:00")).astimezone(tz_es)
                cet_time = dt_es.strftime("%H:%M CET")
                cet_date = dt_es.strftime("%d/%m")
                sort_key = dt_es.isoformat()
            except ValueError:
                pass
        away = g.get("awayTeam", {})
        home = g.get("homeTeam", {})
        out.append({
            "game_id": str(g.get("gameId", "")),
            "tipoff_cet": cet_time,
            "date_es": cet_date,
            "away": away.get("teamTricode", ""),
            "away_name": away.get("teamName", ""),
            "home": home.get("teamTricode", ""),
            "home_name": home.get("teamName", ""),
            "sort_key": sort_key,
        })
    out.sort(key=lambda x: x["sort_key"])
    return out
