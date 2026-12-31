from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
CALENDAR_CACHE_PATH = ROOT_DIR / "sports" / "f1" / "data" / "calendar_cache.json"
JOLPICA_BASE = "https://api.jolpi.ca/ergast/f1"
OPENF1_BASE = "https://api.openf1.org/v1"
USER_AGENT = "ElActa-F1-Calendar/1.0"

SESSION_NAME_MAP = {
    "practice 1": "FirstPractice",
    "practice 2": "SecondPractice",
    "practice 3": "ThirdPractice",
    "sprint qualifying": "SprintQualifying",
    "sprint shootout": "SprintQualifying",
    "sprint": "Sprint",
    "qualifying": "Qualifying",
    "race": "Race",
}


def _http_json(url: str, timeout: int = 15) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _read_store(path: Path = CALENDAR_CACHE_PATH) -> dict[str, Any]:
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("seasons", {})
                data.setdefault("sources", {})
                return data
        except Exception:
            pass
    return {"seasons": {}, "sources": {}, "updated_at": ""}


def _write_store(store: dict[str, Any], path: Path = CALENDAR_CACHE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    store["updated_at"] = datetime.now(timezone.utc).isoformat()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _iso_to_ergast(val: str | None) -> tuple[str | None, str | None]:
    if not val:
        return None, None
    try:
        dt = datetime.fromisoformat(str(val).replace("Z", "+00:00")).astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M:%SZ")
    except ValueError:
        raw = str(val)[:10]
        return (raw if len(raw) == 10 else None), None


def fetch_jolpica_calendar(season: int, timeout: int = 12) -> list[dict[str, Any]]:
    payload = _http_json(f"{JOLPICA_BASE}/{season}.json", timeout=timeout)
    races = ((payload.get("MRData") or {}).get("RaceTable") or {}).get("Races") or []
    return [r for r in races if isinstance(r, dict) and r.get("date")]


def fetch_openf1_calendar(season: int, timeout: int = 20) -> tuple[list[dict[str, Any]], int]:
    meetings = _http_json(f"{OPENF1_BASE}/meetings?year={season}", timeout=timeout)
    if not isinstance(meetings, list):
        return [], 0

    sessions_by_meeting: dict[int, list[dict[str, Any]]] = {}
    try:
        sessions = _http_json(f"{OPENF1_BASE}/sessions?year={season}", timeout=timeout)
        if isinstance(sessions, list):
            for s in sessions:
                if not isinstance(s, dict):
                    continue
                mk = s.get("meeting_key")
                if mk is not None:
                    sessions_by_meeting.setdefault(int(mk), []).append(s)
    except Exception:
        pass

    gp_meetings = [
        m for m in meetings
        if isinstance(m, dict)
        and "test" not in str(m.get("meeting_name") or "").lower()
        and m.get("date_start")
    ]
    gp_meetings.sort(key=lambda m: str(m.get("date_start") or ""))

    races: list[dict[str, Any]] = []
    with_sessions = 0
    for idx, m in enumerate(gp_meetings, 1):
        mk = m.get("meeting_key")
        m_sessions = sessions_by_meeting.get(int(mk), []) if mk is not None else []
        if m_sessions:
            with_sessions += 1

        race_obj: dict[str, Any] = {
            "season": str(season),
            "round": str(idx),
            "raceName": str(m.get("meeting_name") or f"Grand Prix {idx}").strip(),
            "Circuit": {
                "circuitId": str(m.get("circuit_short_name") or "").strip().lower().replace(" ", "_"),
                "circuitName": str(m.get("circuit_short_name") or m.get("location") or "").strip(),
                "Location": {
                    "locality": str(m.get("location") or "").strip(),
                    "country": str(m.get("country_name") or "").strip(),
                },
            },
            "openf1_meeting_key": mk,
            "calendar_source": "openf1",
        }

        race_date: str | None = None
        race_time: str | None = None
        for s in sorted(m_sessions, key=lambda x: str(x.get("date_start") or "")):
            sname = str(s.get("session_name") or "").strip().lower()
            erg_key = SESSION_NAME_MAP.get(sname)
            if not erg_key:
                continue
            d_str, t_str = _iso_to_ergast(s.get("date_start"))
            if not d_str:
                continue
            if erg_key == "Race":
                race_date, race_time = d_str, t_str
            else:
                entry: dict[str, str] = {"date": d_str}
                if t_str:
                    entry["time"] = t_str
                race_obj[erg_key] = entry

        if not race_date:
            end_d, _ = _iso_to_ergast(m.get("date_end"))
            start_d, start_t = _iso_to_ergast(m.get("date_start"))
            if end_d:
                race_date = end_d
            elif start_d:
                race_date = (datetime.fromisoformat(start_d).date() + timedelta(days=2)).isoformat()
            race_time = race_time or start_t
            if start_d and "FirstPractice" not in race_obj:
                fp_entry: dict[str, str] = {"date": start_d}
                if start_t:
                    fp_entry["time"] = start_t
                race_obj["FirstPractice"] = fp_entry

        if not race_date:
            continue
        race_obj["date"] = race_date
        if race_time:
            race_obj["time"] = race_time
        races.append(race_obj)

    return races, with_sessions


def main() -> int:
    parser = argparse.ArgumentParser(description="Actualiza sports/f1/data/calendar_cache.json sin borrar temporadas previas.")
    parser.add_argument("--season", type=int, required=True)
    parser.add_argument("--upgrade-if-jolpica", action="store_true", help="Si falta la temporada o viene de OpenF1, intenta cargar Jolpica (y si no, OpenF1).")
    parser.add_argument("--prefer", choices=("jolpica", "openf1"), default="jolpica")
    parser.add_argument("--max-age-days", type=int, default=7)
    parser.add_argument("--from-file", type=Path, help="Importar JSON Ergast/Jolpica local")
    args = parser.parse_args()

    store = _read_store()
    s_key = str(args.season)
    existing = store["seasons"].get(s_key) or []
    existing_source = (store.get("sources") or {}).get(s_key) or ("jolpica" if existing and not any(r.get("calendar_source") == "openf1" for r in existing) else "")

    if args.from_file:
        raw = json.loads(args.from_file.read_text(encoding="utf-8"))
        races = raw if isinstance(raw, list) else (((raw.get("MRData") or {}).get("RaceTable") or {}).get("Races") or [])
        if not races:
            print(f"[ERROR] {args.from_file} no contiene carreras válidas.")
            return 1
        store["seasons"][s_key] = races
        store.setdefault("sources", {})[s_key] = "manual_file"
        _write_store(store)
        print(f"[OK] Temporada {s_key} importada desde {args.from_file}: {len(races)} GPs.")
        return 0

    if args.upgrade_if_jolpica and existing:
        if existing_source == "jolpica":
            print(f"[SKIP] Temporada {s_key} ya está cacheada desde Jolpica ({len(existing)} GPs).")
            return 0
        updated_at = str(store.get("updated_at") or "")
        if updated_at:
            try:
                last_dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                if (datetime.now(timezone.utc) - last_dt).days < args.max_age_days:
                    print(f"[SKIP] Temporada {s_key} ({existing_source}, {len(existing)} GPs) revisada hace <{args.max_age_days} días.")
                    return 0
            except ValueError:
                pass

    # Intento 1: Jolpica (si prefer=jolpica o upgrade_if_jolpica)
    if args.prefer == "jolpica" or args.upgrade_if_jolpica:
        try:
            j_races = fetch_jolpica_calendar(args.season)
            if j_races:
                store["seasons"][s_key] = j_races
                store.setdefault("sources", {})[s_key] = "jolpica"
                _write_store(store)
                print(f"[OK] Temporada {s_key} actualizada desde Jolpica: {len(j_races)} GPs.")
                return 0
            print(f"[INFO] Jolpica devolvió 0 GPs para {s_key}.")
        except Exception as exc:
            print(f"[WARN] Jolpica {s_key} falló: {exc}")

    # Si ya tenemos OpenF1 guardado y solo queríamos ver si Jolpica estaba listo, actualizamos timestamp
    if args.upgrade_if_jolpica and existing:
        _write_store(store)
        print(f"[INFO] Se mantiene caché {existing_source} de {s_key} ({len(existing)} GPs).")
        return 0

    # Intento 2: OpenF1 (meetings + sessions)
    try:
        o_races, with_sessions = fetch_openf1_calendar(args.season)
        if o_races:
            store["seasons"][s_key] = o_races
            store.setdefault("sources", {})[s_key] = "openf1"
            _write_store(store)
            print(f"[OK] Temporada {s_key} cacheada desde OpenF1: {len(o_races)} GPs ({with_sessions}/{len(o_races)} con sesiones exactas).")
            return 0
        print(f"[INFO] OpenF1 devolvió 0 GPs para {s_key}.")
    except Exception as exc:
        print(f"[WARN] OpenF1 {s_key} falló: {exc}")

    return 0 if existing else 1


if __name__ == "__main__":
    raise SystemExit(main())
