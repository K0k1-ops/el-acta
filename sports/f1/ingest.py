from __future__ import annotations

import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from core.config import CONTENT_DIR, F1_DATA_DIR

JOLPICA_BASE = "https://api.jolpi.ca/ergast/f1"
OPENF1_BASE = "https://api.openf1.org/v1"

CALENDAR_CACHE_PATH = F1_DATA_DIR / "calendar_cache.json"
RAW_CACHE_DIR = CONTENT_DIR / "f1" / "_cache"

GP_SESSION_NAMES = {
    "Practice 1",
    "Practice 2",
    "Practice 3",
    "Sprint Qualifying",
    "Sprint",
    "Qualifying",
    "Race",
}

_HTTP = requests.Session()
_HTTP.headers.update({"User-Agent": "ElActa-F1/0.1 (+editorial-stats)"})


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "evento"


def _read_json(path: Path) -> Any | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _http_get_json(url: str, cache_path: Path | None = None, use_cache: bool = True, pause: float = 0.0) -> Any | None:
    if use_cache and cache_path and cache_path.is_file():
        cached = _read_json(cache_path)
        if cached is not None:
            return cached

    if pause > 0:
        time.sleep(pause)

    for attempt in range(3):
        try:
            resp = _HTTP.get(url, timeout=20)
            if resp.status_code == 429:
                time.sleep(1.6 * (attempt + 1))
                continue
            if resp.status_code >= 400:
                print(f"  [WARN] HTTP {resp.status_code} en {url}")
                return None
            data = resp.json()
            if cache_path is not None:
                _write_json(cache_path, data)
            return data
        except Exception as exc:
            if attempt == 2:
                print(f"  [WARN] Error consultando {url}: {exc}")
                return None
            time.sleep(1.2 * (attempt + 1))
    return None


def load_spanish_drivers() -> list[dict[str, Any]]:
    path = F1_DATA_DIR / "spanish_drivers.json"
    data = _read_json(path) or {}
    return [d for d in data.get("drivers", []) if d.get("active", True)]


def load_calendar(season: int, use_cache: bool = True) -> list[dict[str, Any]]:
    store = _read_json(CALENDAR_CACHE_PATH)
    if not isinstance(store, dict):
        store = {"seasons": {}}
    seasons = store.setdefault("seasons", {})
    key = str(season)

    if use_cache and isinstance(seasons.get(key), list) and seasons[key]:
        return seasons[key]

    data = _http_get_json(f"{JOLPICA_BASE}/{season}.json?limit=100", use_cache=False)
    races = (data or {}).get("MRData", {}).get("RaceTable", {}).get("Races", [])
    if races:
        seasons[key] = races
        store["updated_at"] = datetime.now(timezone.utc).isoformat()
        _write_json(CALENDAR_CACHE_PATH, store)
        return races
    return seasons.get(key, []) if isinstance(seasons.get(key), list) else []


def is_sprint_weekend(race: dict[str, Any]) -> bool:
    return any("sprint" in k.lower() for k in race.keys())


def _parse_iso_date(val: str | None) -> date | None:
    if not val:
        return None
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        return None


def race_window_dates(race: dict[str, Any]) -> tuple[date | None, date | None]:
    session_dates: list[date] = []
    for key in (
        "FirstPractice",
        "SecondPractice",
        "ThirdPractice",
        "SprintQualifying",
        "Sprint",
        "Qualifying",
    ):
        sess = race.get(key)
        if isinstance(sess, dict):
            d = _parse_iso_date(sess.get("date"))
            if d:
                session_dates.append(d)
    r_date = _parse_iso_date(race.get("date"))
    if r_date:
        session_dates.append(r_date)
    if not session_dates:
        return None, None
    return min(session_dates), (r_date or max(session_dates)) + timedelta(days=1)


def find_active_gp(races: list[dict[str, Any]], today_utc: date | None = None) -> dict[str, Any] | None:
    today = today_utc or datetime.now(timezone.utc).date()
    for race in races:
        start_d, end_d = race_window_dates(race)
        if start_d and end_d and start_d <= today <= end_d:
            return race
    return None


def _openf1_sessions_for_race(season: int, race: dict[str, Any], use_cache: bool) -> list[dict[str, Any]]:
    cache_file = RAW_CACHE_DIR / f"openf1_sessions_{season}.json"
    all_sessions = _http_get_json(f"{OPENF1_BASE}/sessions?year={season}", cache_path=cache_file, use_cache=use_cache, pause=0.35)
    if not isinstance(all_sessions, list):
        return []

    target_date = _parse_iso_date(race.get("date"))
    if not target_date:
        return []

    best_meeting = None
    best_diff = 999
    for s in all_sessions:
        if s.get("session_name") != "Race":
            continue
        sd = _parse_iso_date(s.get("date_start"))
        if not sd:
            continue
        diff = abs((sd - target_date).days)
        if diff <= 1 and diff < best_diff:
            best_diff = diff
            best_meeting = s.get("meeting_key")

    if best_meeting is None:
        return []

    gp_sessions = [
        s for s in all_sessions
        if s.get("meeting_key") == best_meeting and s.get("session_name") in GP_SESSION_NAMES
    ]
    gp_sessions.sort(key=lambda x: str(x.get("date_start") or ""))
    return gp_sessions


def fetch_raw_weekend(season: int, round_num: int, use_cache: bool = True) -> dict[str, Any]:
    races = load_calendar(season, use_cache=use_cache)
    race = next((r for r in races if str(r.get("round")) == str(round_num)), None)
    if not race:
        raise ValueError(f"Ronda {round_num} no encontrada en calendario F1 {season}.")

    r_tag = f"{season}_R{int(round_num):02d}"
    r_cache = RAW_CACHE_DIR / r_tag
    sprint_wk = is_sprint_weekend(race)

    jolpica: dict[str, Any] = {
        "qualifying": _http_get_json(
            f"{JOLPICA_BASE}/{season}/{round_num}/qualifying.json",
            cache_path=r_cache / "jolpica_qualifying.json",
            use_cache=use_cache,
        ),
        "results": _http_get_json(
            f"{JOLPICA_BASE}/{season}/{round_num}/results.json",
            cache_path=r_cache / "jolpica_results.json",
            use_cache=use_cache,
        ),
        "sprint": _http_get_json(
            f"{JOLPICA_BASE}/{season}/{round_num}/sprint.json",
            cache_path=r_cache / "jolpica_sprint.json",
            use_cache=use_cache,
        ) if sprint_wk else None,
        "driver_standings": _http_get_json(
            f"{JOLPICA_BASE}/{season}/{round_num}/driverStandings.json",
            cache_path=r_cache / "jolpica_driver_standings.json",
            use_cache=use_cache,
        ),
        "constructor_standings": _http_get_json(
            f"{JOLPICA_BASE}/{season}/{round_num}/constructorStandings.json",
            cache_path=r_cache / "jolpica_constructor_standings.json",
            use_cache=use_cache,
        ),
    }

    of1_sessions = _openf1_sessions_for_race(season, race, use_cache=use_cache)
    drivers_list: list[dict[str, Any]] = []
    of1_results: dict[str, list[dict[str, Any]]] = {}
    stints: list[dict[str, Any]] = []
    pit_stops: list[dict[str, Any]] = []

    if of1_sessions:
        # Priorizar Race o Qualifying para obtener la lista completa de pilotos/colores
        driver_sess = next((s for s in of1_sessions if s.get("session_name") == "Race"), None) or of1_sessions[-1]
        d_sk = driver_sess.get("session_key")
        dl = _http_get_json(
            f"{OPENF1_BASE}/drivers?session_key={d_sk}",
            cache_path=r_cache / f"openf1_drivers_{d_sk}.json",
            use_cache=use_cache,
            pause=0.4,
        )
        if isinstance(dl, list):
            drivers_list = dl

        for sess in of1_sessions:
            sk = sess.get("session_key")
            sname = str(sess.get("session_name") or "")
            res = _http_get_json(
                f"{OPENF1_BASE}/session_result?session_key={sk}",
                cache_path=r_cache / f"openf1_result_{sk}_{slugify(sname)}.json",
                use_cache=use_cache,
                pause=0.4,
            )
            if isinstance(res, list):
                of1_results[sname] = res

            if sname == "Race":
                st = _http_get_json(
                    f"{OPENF1_BASE}/stints?session_key={sk}",
                    cache_path=r_cache / f"openf1_stints_{sk}.json",
                    use_cache=use_cache,
                    pause=0.4,
                )
                if isinstance(st, list):
                    stints = st

                pt = _http_get_json(
                    f"{OPENF1_BASE}/pit?session_key={sk}",
                    cache_path=r_cache / f"openf1_pit_{sk}.json",
                    use_cache=use_cache,
                    pause=0.4,
                )
                if isinstance(pt, list):
                    pit_stops = pt

    return {
        "season": season,
        "round": int(round_num),
        "gp_slug": f"R{int(round_num):02d}-{slugify(race.get('raceName', 'gp'))}",
        "is_sprint": sprint_wk,
        "race_meta": race,
        "spanish_drivers": load_spanish_drivers(),
        "jolpica": jolpica,
        "openf1": {
            "sessions": of1_sessions,
            "drivers": drivers_list,
            "results": of1_results,
            "stints": stints,
            "pit": pit_stops,
        },
    }
