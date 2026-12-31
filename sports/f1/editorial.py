from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.config import TIMEZONE_ES

MONTHS_ES = {
    1: "enero", 2: "febrero", 3: "marzo", 4: "abril",
    5: "mayo", 6: "junio", 7: "julio", 8: "agosto",
    9: "septiembre", 10: "octubre", 11: "noviembre", 12: "diciembre",
}

WEEKDAYS_ES = {
    0: "lunes", 1: "martes", 2: "miércoles", 3: "jueves",
    4: "viernes", 5: "sábado", 6: "domingo",
}

STATUS_ES = {
    "finished": "Meta",
    "retired": "Abandono",
    "accident": "Accidente",
    "collision": "Colisión",
    "collision damage": "Daños colisión",
    "engine": "Motor",
    "power unit": "Unidad de potencia",
    "gearbox": "Caja de cambios",
    "transmission": "Transmisión",
    "hydraulics": "Hidráulica",
    "electrical": "Eléctrico",
    "brakes": "Frenos",
    "suspension": "Suspensión",
    "puncture": "Pinchazo",
    "wheel": "Rueda",
    "spun off": "Trompo",
    "did not start": "No salió",
    "disqualified": "Descalificado",
    "withdrew": "Retirado",
    "overheating": "Sobrecalentamiento",
    "water pressure": "Presión de agua",
    "oil leak": "Fuga de aceite",
    "fuel pressure": "Presión de combustible",
    "exhaust": "Escape",
}

COMPOUND_ES = {
    "SOFT": ("Blando", "#D92D20", "#FFFFFF"),
    "MEDIUM": ("Medio", "#C99300", "#14161A"),
    "HARD": ("Duro", "#4B525C", "#FFFFFF"),
    "INTERMEDIATE": ("Intermedio", "#1B7A43", "#FFFFFF"),
    "WET": ("Lluvia", "#1D5FA7", "#FFFFFF"),
}

SESSION_LABEL_ES = {
    "Practice 1": "Libres 1",
    "Practice 2": "Libres 2",
    "Practice 3": "Libres 3",
    "Sprint Qualifying": "Clasificación Sprint",
    "Sprint": "Carrera Sprint",
    "Qualifying": "Clasificación",
    "Race": "Carrera",
}

SESSION_SHORT_CODE = {
    "Practice 1": "FP1",
    "Practice 2": "FP2",
    "Practice 3": "FP3",
    "Sprint Qualifying": "SQ",
    "Sprint": "SPR",
    "Qualifying": "Q",
    "Race": "RACE",
}

GP_NAME_ES = {
    "australian grand prix": "GP de Australia",
    "chinese grand prix": "GP de China",
    "japanese grand prix": "GP de Japón",
    "bahrain grand prix": "GP de Baréin",
    "saudi arabian grand prix": "GP de Arabia Saudí",
    "miami grand prix": "GP de Miami",
    "emilia romagna grand prix": "GP de Emilia-Romaña",
    "monaco grand prix": "GP de Mónaco",
    "spanish grand prix": "GP de España",
    "canadian grand prix": "GP de Canadá",
    "austrian grand prix": "GP de Austria",
    "british grand prix": "GP de Gran Bretaña",
    "belgian grand prix": "GP de Bélgica",
    "hungarian grand prix": "GP de Hungría",
    "dutch grand prix": "GP de Países Bajos",
    "italian grand prix": "GP de Italia",
    "azerbaijan grand prix": "GP de Azerbaiyán",
    "singapore grand prix": "GP de Singapur",
    "united states grand prix": "GP de Estados Unidos",
    "mexico city grand prix": "GP de Ciudad de México",
    "são paulo grand prix": "GP de São Paulo",
    "sao paulo grand prix": "GP de São Paulo",
    "las vegas grand prix": "GP de Las Vegas",
    "qatar grand prix": "GP de Catar",
    "abu dhabi grand prix": "GP de Abu Dabi",
    "madrid grand prix": "GP de Madrid",
}


def gp_title_es(raw_name: str) -> str:
    key = (raw_name or "").strip().lower()
    if key in GP_NAME_ES:
        return GP_NAME_ES[key]
    return raw_name.replace("Grand Prix", "GP")


def _fmt_date_es(iso_str: str | None) -> str:
    if not iso_str:
        return ""
    try:
        s = str(iso_str)
        if "T" in s:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(ZoneInfo(TIMEZONE_ES))
            return f"{WEEKDAYS_ES[dt.weekday()].capitalize()} {dt.day} de {MONTHS_ES[dt.month]} de {dt.year}"
        d = datetime.strptime(s[:10], "%Y-%m-%d")
        return f"{WEEKDAYS_ES[d.weekday()].capitalize()} {d.day} de {MONTHS_ES[d.month]} de {d.year}"
    except Exception:
        return str(iso_str)[:10]


def _fmt_time_cet(iso_str: str | None) -> str:
    if not iso_str or "T" not in str(iso_str):
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone(ZoneInfo(TIMEZONE_ES))
        return dt.strftime("%H:%M") + " CET/CEST"
    except Exception:
        return ""


def _safe_int(val: Any) -> int | None:
    try:
        if val is None or val == "":
            return None
        return int(float(val))
    except (TypeError, ValueError):
        return None


def _safe_float(val: Any) -> float | None:
    try:
        if val is None or val == "":
            return None
        return float(val)
    except (TypeError, ValueError):
        return None


def _fmt_lap_sec(sec: float | None) -> str:
    if sec is None or sec <= 0:
        return "—"
    mins = int(sec // 60)
    rem = sec - mins * 60
    if mins > 0:
        return f"{mins}:{rem:06.3f}"
    return f"{rem:.3f} s"


def _last_numeric(val: Any) -> float | None:
    if isinstance(val, (list, tuple)):
        nums = [_safe_float(x) for x in val]
        nums = [x for x in nums if x is not None and x > 0]
        return nums[-1] if nums else None
    return _safe_float(val)


def _fmt_gap(val: Any, pos: int | None = None, dnf: bool = False, dns: bool = False, dsq: bool = False) -> str:
    if dsq:
        return "DSQ"
    if dns:
        return "DNS"
    if dnf:
        return "DNF"
    if pos == 1:
        return "Líder"
    if val is None or val == "":
        return "—"
    if isinstance(val, (list, tuple)):
        non_empty = [x for x in val if x is not None and x != ""]
        if not non_empty:
            return "—"
        val = non_empty[-1]
    if isinstance(val, str):
        s = val.strip()
        m = re.match(r"\+?(\d+)\s*LAP", s, flags=re.I)
        if m:
            n = int(m.group(1))
            return f"+{n} {'vuelta' if n == 1 else 'vueltas'}"
        f = _safe_float(s.lstrip("+"))
        if f is not None:
            return f"+{f:.3f} s"
        return s
    f = _safe_float(val)
    if f is None:
        return "—"
    if f == 0:
        return "Líder"
    return f"+{f:.3f} s"


def _translate_status(raw: str | None) -> str:
    if not raw:
        return "—"
    s = str(raw).strip()
    low = s.lower()
    if low in STATUS_ES:
        return STATUS_ES[low]
    m = re.match(r"\+(\d+)\s*lap", low)
    if m:
        n = int(m.group(1))
        return f"+{n} {'vuelta' if n == 1 else 'vueltas'}"
    return s


def _normalize_color(hex_str: str | None) -> str:
    if not hex_str:
        return "#4B525C"
    s = str(hex_str).strip().lstrip("#")
    if re.fullmatch(r"[0-9A-Fa-f]{6}", s):
        return f"#{s.upper()}"
    return "#4B525C"


def _build_drivers_map(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    dmap: dict[str, dict[str, Any]] = {}
    for d in raw.get("openf1", {}).get("drivers", []):
        num = str(d.get("driver_number") or "").strip()
        if not num:
            continue
        first = str(d.get("first_name") or "").strip()
        last = str(d.get("last_name") or "").strip()
        full = f"{first} {last}".strip() or str(d.get("full_name") or d.get("broadcast_name") or f"#{num}").title()
        dmap[num] = {
            "number": num,
            "code": str(d.get("name_acronym") or "").upper(),
            "name": full,
            "team": str(d.get("team_name") or "").strip(),
            "team_color": _normalize_color(d.get("team_colour")),
            "driver_id": "",
        }
    return dmap


def _is_spanish(row: dict[str, Any], spanish_cfg: list[dict[str, Any]]) -> bool:
    num = str(row.get("number") or "").strip()
    code = str(row.get("code") or "").upper().strip()
    did = str(row.get("driver_id") or "").lower().strip()
    for sp in spanish_cfg:
        if num and str(sp.get("number") or "") == num:
            return True
        if code and str(sp.get("code") or "").upper() == code:
            return True
        if did and str(sp.get("driver_id") or "").lower() == did:
            return True
    return False


def _extract_jolpica_list(payload: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    races = (payload or {}).get("MRData", {}).get("RaceTable", {}).get("Races", [])
    if not races:
        return []
    return list(races[0].get(key) or [])


def _extract_standings(payload: dict[str, Any] | None, key: str) -> list[dict[str, Any]]:
    lists = (payload or {}).get("MRData", {}).get("StandingsTable", {}).get("StandingsLists", [])
    if not lists:
        return []
    return list(lists[0].get(key) or [])


def _session_meta_map(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(s.get("session_name") or ""): s for s in raw.get("openf1", {}).get("sessions", [])}


def _build_of1_session(sname: str, raw: dict[str, Any], dmap: dict[str, dict[str, Any]], smap: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s_info = smap.get(sname, {})
    rows_raw = list(raw.get("openf1", {}).get("results", {}).get(sname, []))
    rows_raw.sort(key=lambda r: (_safe_int(r.get("position")) is None, _safe_int(r.get("position")) or 999))

    results: list[dict[str, Any]] = []
    for r in rows_raw:
        num = str(r.get("driver_number") or "").strip()
        d = dmap.get(num, {"number": num, "code": f"#{num}", "name": f"Piloto #{num}", "team": "", "team_color": "#4B525C", "driver_id": ""})
        pos = _safe_int(r.get("position"))
        dnf = bool(r.get("dnf"))
        dns = bool(r.get("dns"))
        dsq = bool(r.get("dsq"))
        best_sec = _last_numeric(r.get("duration"))
        dur_list = r.get("duration") if isinstance(r.get("duration"), list) else None
        q_segs = {}
        if dur_list:
            for idx, qk in enumerate(("q1", "q2", "q3")):
                if idx < len(dur_list) and _safe_float(dur_list[idx]):
                    q_segs[qk] = _fmt_lap_sec(_safe_float(dur_list[idx]))
        results.append({
            "position": pos,
            "position_label": str(pos) if pos is not None else ("DSQ" if dsq else "DNS" if dns else "DNF" if dnf else "—"),
            "number": num,
            "code": d["code"],
            "name": d["name"],
            "driver_id": d.get("driver_id", ""),
            "team": d["team"],
            "team_color": d["team_color"],
            "time_display": _fmt_lap_sec(best_sec),
            "gap_display": _fmt_gap(r.get("gap_to_leader"), pos=pos, dnf=dnf, dns=dns, dsq=dsq),
            "laps": _safe_int(r.get("number_of_laps")),
            "points": r.get("points"),
            "status_display": "Descalificado" if dsq else "No salió" if dns else "Abandono" if dnf else "Clasificado",
            "segments": q_segs,
        })

    return {
        "code": SESSION_SHORT_CODE.get(sname, sname.upper()),
        "name_raw": sname,
        "label_es": SESSION_LABEL_ES.get(sname, sname),
        "start_utc": s_info.get("date_start"),
        "date_es": _fmt_date_es(s_info.get("date_start")),
        "time_es": _fmt_time_cet(s_info.get("date_start")),
        "status": "completed" if results else "pending",
        "source": "OpenF1",
        "results": results,
    }


def _build_jolpica_qualifying(raw: dict[str, Any], dmap: dict[str, dict[str, Any]], smap: dict[str, dict[str, Any]]) -> dict[str, Any]:
    s_info = smap.get("Qualifying", {})
    j_rows = _extract_jolpica_list(raw.get("jolpica", {}).get("qualifying"), "QualifyingResults")
    results: list[dict[str, Any]] = []
    seen_nums: set[str] = set()

    for r in j_rows:
        drv = r.get("Driver", {})
        con = r.get("Constructor", {})
        num = str(r.get("number") or drv.get("permanentNumber") or "").strip()
        seen_nums.add(num)
        meta = dmap.get(num, {})
        q1, q2, q3 = r.get("Q1") or "", r.get("Q2") or "", r.get("Q3") or ""
        best = q3 or q2 or q1 or "—"
        pos = _safe_int(r.get("position"))
        results.append({
            "position": pos,
            "position_label": str(pos) if pos is not None else "—",
            "number": num,
            "code": str(drv.get("code") or meta.get("code") or "").upper(),
            "name": f"{drv.get('givenName', '')} {drv.get('familyName', '')}".strip(),
            "driver_id": str(drv.get("driverId") or ""),
            "team": str(con.get("name") or meta.get("team") or ""),
            "team_color": meta.get("team_color", "#4B525C"),
            "time_display": best,
            "gap_display": "Pole" if pos == 1 else "",
            "segments": {k: v for k, v in (("q1", q1), ("q2", q2), ("q3", q3)) if v},
            "status_display": "Q3" if q3 else ("Q2" if q2 else ("Q1" if q1 else "Sin tiempo")),
        })

    # Completar con pilotos sin tiempo registrados en OpenF1 (ej. DNS/accidente en Q1)
    of1_q = raw.get("openf1", {}).get("results", {}).get("Qualifying", [])
    for r in of1_q:
        num = str(r.get("driver_number") or "").strip()
        if not num or num in seen_nums:
            continue
        meta = dmap.get(num, {"code": f"#{num}", "name": f"Piloto #{num}", "team": "", "team_color": "#4B525C"})
        dnf, dns, dsq = bool(r.get("dnf")), bool(r.get("dns")), bool(r.get("dsq"))
        results.append({
            "position": None,
            "position_label": "DSQ" if dsq else "DNS" if dns else "NC",
            "number": num,
            "code": meta.get("code", ""),
            "name": meta.get("name", f"Piloto #{num}"),
            "driver_id": "",
            "team": meta.get("team", ""),
            "team_color": meta.get("team_color", "#4B525C"),
            "time_display": "—",
            "gap_display": "Sin tiempo",
            "segments": {},
            "status_display": "Descalificado" if dsq else "No salió" if dns else "Sin tiempo",
        })

    return {
        "code": "Q",
        "name_raw": "Qualifying",
        "label_es": "Clasificación",
        "start_utc": s_info.get("date_start"),
        "date_es": _fmt_date_es(s_info.get("date_start")),
        "time_es": _fmt_time_cet(s_info.get("date_start")),
        "status": "completed" if results else "pending",
        "source": "Jolpica + OpenF1",
        "results": results,
    }


def _build_jolpica_race_like(
    sname: str,
    jolpica_payload: dict[str, Any] | None,
    result_key: str,
    raw: dict[str, Any],
    dmap: dict[str, dict[str, Any]],
    smap: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    s_info = smap.get(sname, {})
    j_rows = _extract_jolpica_list(jolpica_payload, result_key)
    of1_rows = raw.get("openf1", {}).get("results", {}).get(sname, [])
    of1_by_num = {str(r.get("driver_number") or "").strip(): r for r in of1_rows}

    results: list[dict[str, Any]] = []
    for r in j_rows:
        drv = r.get("Driver", {})
        con = r.get("Constructor", {})
        num = str(r.get("number") or drv.get("permanentNumber") or "").strip()
        meta = dmap.get(num, {})
        of1 = of1_by_num.get(num, {})
        pos = _safe_int(r.get("position"))
        pos_text = str(r.get("positionText") or "")
        grid = _safe_int(r.get("grid"))
        status_raw = str(r.get("status") or "")
        status_es = _translate_status(status_raw)
        is_classified = pos_text.isdigit() and not bool(of1.get("dnf")) and not bool(of1.get("dsq")) and not bool(of1.get("dns"))
        gain = (grid - pos) if (grid is not None and grid > 0 and pos is not None and is_classified) else None
        t_obj = r.get("Time") if isinstance(r.get("Time"), dict) else {}
        t_str = str(t_obj.get("time") or "")
        fl = r.get("FastestLap") if isinstance(r.get("FastestLap"), dict) else {}
        fl_time = fl.get("Time", {}).get("time") if isinstance(fl.get("Time"), dict) else None

        results.append({
            "position": pos,
            "position_label": pos_text if pos_text else (str(pos) if pos is not None else "—"),
            "grid": grid,
            "gain": gain,
            "number": num,
            "code": str(drv.get("code") or meta.get("code") or "").upper(),
            "name": f"{drv.get('givenName', '')} {drv.get('familyName', '')}".strip(),
            "driver_id": str(drv.get("driverId") or ""),
            "team": str(con.get("name") or meta.get("team") or ""),
            "team_color": meta.get("team_color", "#4B525C"),
            "laps": _safe_int(r.get("laps")),
            "points": r.get("points"),
            "time_display": t_str if pos == 1 and t_str else (t_str if t_str else status_es),
            "gap_display": "Líder" if pos == 1 else (t_str if t_str else status_es),
            "status_raw": status_raw,
            "status_display": status_es,
            "is_classified": is_classified,
            "fastest_lap_rank": _safe_int(fl.get("rank")),
            "fastest_lap_time": fl_time,
            "fastest_lap_num": _safe_int(fl.get("lap")),
        })

    return {
        "code": SESSION_SHORT_CODE.get(sname, sname.upper()),
        "name_raw": sname,
        "label_es": SESSION_LABEL_ES.get(sname, sname),
        "start_utc": s_info.get("date_start"),
        "date_es": _fmt_date_es(s_info.get("date_start")),
        "time_es": _fmt_time_cet(s_info.get("date_start")),
        "status": "completed" if results else "pending",
        "source": "Jolpica + OpenF1",
        "results": results,
    }


def _compute_teammate_duels(results: list[dict[str, Any]], label: str) -> list[dict[str, Any]]:
    by_team: dict[str, list[dict[str, Any]]] = {}
    for r in results:
        team = r.get("team") or ""
        if not team:
            continue
        by_team.setdefault(team, []).append(r)

    duels: list[dict[str, Any]] = []
    for team, members in sorted(by_team.items()):
        if len(members) < 2:
            continue
        ranked = sorted(members, key=lambda x: (x.get("position") is None, x.get("position") or 999))
        a, b = ranked[0], ranked[1]
        if a.get("position") is None and b.get("position") is None:
            continue
        gap = (b["position"] - a["position"]) if (a.get("position") is not None and b.get("position") is not None) else None
        duels.append({
            "session": label,
            "team": team,
            "team_color": a.get("team_color", "#4B525C"),
            "winner_code": a.get("code"),
            "winner_name": a.get("name"),
            "winner_pos": a.get("position_label"),
            "loser_code": b.get("code"),
            "loser_name": b.get("name"),
            "loser_pos": b.get("position_label"),
            "pos_diff": gap,
        })
    return duels


def _build_standings_payload(raw: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    drv_raw = _extract_standings(raw.get("jolpica", {}).get("driver_standings"), "DriverStandings")
    con_raw = _extract_standings(raw.get("jolpica", {}).get("constructor_standings"), "ConstructorStandings")
    dmap = _build_drivers_map(raw)
    color_by_team: dict[str, str] = {}
    for d in dmap.values():
        if d.get("team"):
            color_by_team[d["team"].lower()] = d["team_color"]

    drivers: list[dict[str, Any]] = []
    for item in drv_raw:
        drv = item.get("Driver", {})
        cons = item.get("Constructors") or []
        team = cons[0].get("name", "") if cons else ""
        num = str(drv.get("permanentNumber") or "")
        drivers.append({
            "position": _safe_int(item.get("position")),
            "code": str(drv.get("code") or "").upper(),
            "number": num,
            "driver_id": str(drv.get("driverId") or ""),
            "name": f"{drv.get('givenName', '')} {drv.get('familyName', '')}".strip(),
            "team": team,
            "team_color": dmap.get(num, {}).get("team_color", color_by_team.get(team.lower(), "#4B525C")),
            "points": str(item.get("points") or "0"),
            "wins": _safe_int(item.get("wins")) or 0,
        })

    constructors: list[dict[str, Any]] = []
    for item in con_raw:
        con = item.get("Constructor", {})
        name = str(con.get("name") or "")
        constructors.append({
            "position": _safe_int(item.get("position")),
            "name": name,
            "team_color": color_by_team.get(name.lower(), "#4B525C"),
            "points": str(item.get("points") or "0"),
            "wins": _safe_int(item.get("wins")) or 0,
        })
    return {"drivers": drivers, "constructors": constructors}


def _build_lupa_data(race_sess: dict[str, Any], qualy_sess: dict[str, Any], raw: dict[str, Any], dmap: dict[str, dict[str, Any]]) -> dict[str, Any]:
    race_rows = race_sess.get("results", [])
    by_num_race = {r["number"]: r for r in race_rows}

    # Stints / estrategia de neumáticos
    stints_raw = raw.get("openf1", {}).get("stints", [])
    by_driver_stints: dict[str, list[dict[str, Any]]] = {}
    max_lap = 0
    compound_counts: dict[str, int] = {}

    for s in stints_raw:
        num = str(s.get("driver_number") or "").strip()
        if not num:
            continue
        ls = _safe_int(s.get("lap_start")) or 1
        le = _safe_int(s.get("lap_end")) or ls
        if le > max_lap:
            max_lap = le
        comp_raw = str(s.get("compound") or "").upper().strip()
        label_es, bg, fg = COMPOUND_ES.get(comp_raw, (comp_raw or "—", "#8B939E", "#FFFFFF"))
        if comp_raw:
            compound_counts[label_es] = compound_counts.get(label_es, 0) + 1
        by_driver_stints.setdefault(num, []).append({
            "stint": _safe_int(s.get("stint_number")) or 1,
            "lap_start": ls,
            "lap_end": max(le, ls),
            "laps": max(1, le - ls + 1),
            "compound": comp_raw or "UNKNOWN",
            "compound_es": label_es,
            "color": bg,
            "text_color": fg,
            "tyre_age": _safe_int(s.get("tyre_age_at_start")) or 0,
        })

    strategies: list[dict[str, Any]] = []
    for r in race_rows:
        st_list = sorted(by_driver_stints.get(r["number"], []), key=lambda x: (x["stint"], x["lap_start"]))
        if not st_list:
            continue
        strategies.append({
            "position": r.get("position"),
            "position_label": r.get("position_label"),
            "number": r["number"],
            "code": r["code"],
            "name": r["name"],
            "team": r["team"],
            "team_color": r["team_color"],
            "stops": max(0, len(st_list) - 1),
            "stints": st_list,
        })

    # Paradas más rápidas (preferencia por stop_duration si existe)
    pits_raw = raw.get("openf1", {}).get("pit", [])
    stop_candidates: list[dict[str, Any]] = []
    has_box_stop = any((_safe_float(p.get("stop_duration")) or 0) > 1.0 for p in pits_raw)
    metric_key = "stop_duration" if has_box_stop else "pit_duration"
    metric_label = "Parada en cajón (s)" if has_box_stop else "Paso por pit lane (s)"
    lo, hi = (1.2, 20.0) if has_box_stop else (10.0, 90.0)

    for p in pits_raw:
        val = _safe_float(p.get(metric_key))
        if val is None and not has_box_stop:
            val = _safe_float(p.get("lane_duration"))
        if val is None or not (lo <= val <= hi):
            continue
        num = str(p.get("driver_number") or "").strip()
        meta = by_num_race.get(num) or dmap.get(num, {"code": f"#{num}", "name": f"Piloto #{num}", "team": "", "team_color": "#4B525C"})
        stop_candidates.append({
            "number": num,
            "code": meta.get("code", ""),
            "name": meta.get("name", ""),
            "team": meta.get("team", ""),
            "team_color": meta.get("team_color", "#4B525C"),
            "lap": _safe_int(p.get("lap_number")),
            "duration_sec": round(val, 2),
        })
    stop_candidates.sort(key=lambda x: x["duration_sec"])
    fastest_stops = stop_candidates[:5]

    # Mayores remontadas
    gainers = [
        r for r in race_rows
        if r.get("is_classified") and r.get("gain") is not None and r["gain"] > 0
    ]
    gainers.sort(key=lambda x: (-x["gain"], x.get("position") or 99))
    biggest_gainers = [
        {
            "code": r["code"],
            "name": r["name"],
            "team": r["team"],
            "team_color": r["team_color"],
            "grid": r["grid"],
            "finish": r["position"],
            "gain": r["gain"],
        }
        for r in gainers[:5]
    ]

    # Vuelta rápida oficial
    fl_row = next((r for r in race_rows if r.get("fastest_lap_rank") == 1), None)
    fastest_lap = None
    if fl_row and fl_row.get("fastest_lap_time"):
        fastest_lap = {
            "code": fl_row["code"],
            "name": fl_row["name"],
            "team": fl_row["team"],
            "time": fl_row["fastest_lap_time"],
            "lap": fl_row.get("fastest_lap_num"),
        }

    # Resumen de paradas (moda / reparto)
    stop_dist: dict[int, int] = {}
    for st in strategies:
        c = st["stops"]
        stop_dist[c] = stop_dist.get(c, 0) + 1

    # Curiosidades verificables (calculadas estrictamente de los datos)
    insights: list[str] = []
    winner = next((r for r in race_rows if r.get("position") == 1), None)
    p2 = next((r for r in race_rows if r.get("position") == 2), None)
    if winner:
        pole_note = f"saliendo desde la pole" if winner.get("grid") == 1 else f"desde la P{winner.get('grid')}"
        gap_note = f" con {p2['time_display']} de margen sobre {p2['code']}" if (p2 and p2.get("time_display") and p2["time_display"].startswith("+")) else ""
        insights.append(f"{winner['name']} ({winner['team']}) ganó {pole_note}{gap_note}.")
    if biggest_gainers:
        bg = biggest_gainers[0]
        insights.append(f"Mayor remontada: {bg['name']} subió {bg['gain']} puestos (P{bg['grid']} → P{bg['finish']}).")
    if fastest_stops:
        fs = fastest_stops[0]
        lbl = "parada en cajón" if has_box_stop else "paso por pit lane"
        insights.append(f"Mejor {lbl}: {fs['team']} con {fs['code']} en {fs['duration_sec']:.2f} s (vuelta {fs['lap']}).")
    if fastest_lap:
        insights.append(f"Vuelta rápida oficial: {fastest_lap['name']} en {fastest_lap['time']} (vuelta {fastest_lap['lap']}).")
    dnfs = sum(1 for r in race_rows if not r.get("is_classified"))
    if race_rows:
        insights.append(f"Clasificados en meta: {len(race_rows) - dnfs} de {len(race_rows)} pilotos ({dnfs} no clasificados/retirados).")

    return {
        "total_laps": max_lap or max((r.get("laps") or 0 for r in race_rows), default=0),
        "strategies": strategies,
        "compound_counts": compound_counts,
        "stop_distribution": [{"stops": k, "drivers": v} for k, v in sorted(stop_dist.items())],
        "pit_metric_label": metric_label,
        "fastest_stops": fastest_stops,
        "biggest_gainers": biggest_gainers,
        "fastest_lap": fastest_lap,
        "teammate_duels_race": _compute_teammate_duels(race_rows, "Carrera"),
        "teammate_duels_qualy": _compute_teammate_duels(qualy_sess.get("results", []), "Clasificación"),
        "insights": insights,
    }


def _spanish_snapshot(sessions: list[dict[str, Any]], spanish_cfg: list[dict[str, Any]], standings: dict[str, list[dict[str, Any]]] | None) -> list[dict[str, Any]]:
    st_by_id = {}
    if standings:
        for d in standings.get("drivers", []):
            st_by_id[str(d.get("number") or "")] = d
            if d.get("driver_id"):
                st_by_id[str(d["driver_id"]).lower()] = d

    out: list[dict[str, Any]] = []
    for sp in spanish_cfg:
        entries = []
        for sess in sessions:
            match = next((r for r in sess.get("results", []) if _is_spanish(r, [sp])), None)
            if match:
                entries.append({
                    "session_code": sess["code"],
                    "session_label": sess["label_es"],
                    "position_label": match.get("position_label"),
                    "team": match.get("team"),
                    "team_color": match.get("team_color", "#4B525C"),
                    "time_display": match.get("time_display"),
                    "gap_display": match.get("gap_display"),
                    "status_display": match.get("status_display"),
                    "points": match.get("points"),
                    "grid": match.get("grid"),
                    "gain": match.get("gain"),
                })
        st = st_by_id.get(str(sp.get("number") or "")) or st_by_id.get(str(sp.get("driver_id") or "").lower())
        out.append({
            "name": sp.get("name"),
            "code": sp.get("code"),
            "number": sp.get("number"),
            "entries": entries,
            "standings": st,
        })
    return out


def build_weekend_blocks(raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    race_meta = raw["race_meta"]
    circuit = race_meta.get("Circuit", {})
    loc = circuit.get("Location", {})
    dmap = _build_drivers_map(raw)
    smap = _session_meta_map(raw)
    spanish_cfg = raw.get("spanish_drivers", [])
    is_sprint = bool(raw.get("is_sprint"))

    fp1 = _build_of1_session("Practice 1", raw, dmap, smap)
    fp2 = _build_of1_session("Practice 2", raw, dmap, smap)
    fp3 = _build_of1_session("Practice 3", raw, dmap, smap)
    sq = _build_of1_session("Sprint Qualifying", raw, dmap, smap)
    qualy = _build_jolpica_qualifying(raw, dmap, smap)
    sprint = _build_jolpica_race_like("Sprint", raw.get("jolpica", {}).get("sprint"), "SprintResults", raw, dmap, smap) if is_sprint else None
    race = _build_jolpica_race_like("Race", raw.get("jolpica", {}).get("results"), "Results", raw, dmap, smap)
    standings = _build_standings_payload(raw)
    lupa_data = _build_lupa_data(race, qualy, raw, dmap)

    nav = [
        {"id": "viernes", "label": "Viernes"},
        {"id": "sabado", "label": "Sábado"},
        {"id": "carrera", "label": "Carrera"},
        {"id": "lupa", "label": "La lupa"},
    ]

    base_meta = {
        "sport": "f1",
        "theme": "f1",
        "sport_label": "Fórmula 1",
        "season": raw["season"],
        "round": raw["round"],
        "gp_slug": raw["gp_slug"],
        "event_name": gp_title_es(race_meta.get("raceName", "")),
        "event_name_raw": race_meta.get("raceName", ""),
        "circuit": circuit.get("circuitName", ""),
        "locality": loc.get("locality", ""),
        "country": loc.get("country", ""),
        "race_date": race_meta.get("date", ""),
        "is_sprint_weekend": is_sprint,
        "blocks_nav": nav,
    }

    # --- Viernes ---
    fri_sessions = [fp1, sq] if is_sprint else [fp1, fp2]
    fri_sub = "FP1 y Clasificación Sprint" if is_sprint else "Entrenamientos libres 1 y 2"
    fri_date = fri_sessions[0].get("date_es") or _fmt_date_es(race_meta.get("FirstPractice", {}).get("date"))
    friday_event = {
        **base_meta,
        "block": "viernes",
        "block_label": "Resumen del viernes",
        "kicker": f"F1 · R{raw['round']:02d} · VIERNES",
        "headline": f"{base_meta['event_name']}: cierre del viernes",
        "subtitle": fri_sub,
        "date_label": fri_date,
        "sessions": fri_sessions,
        "context_note": (
            "En formato Sprint, la jornada del viernes ya define la parrilla de la carrera corta."
            if is_sprint else
            "Los tiempos de libres son orientativos: varían según cargas de combustible, mapas de motor y compuesto."
        ),
        "spanish_focus": _spanish_snapshot(fri_sessions, spanish_cfg, None),
        "teammate_duels": [],
        "standings": None,
        "lupa": None,
    }

    # --- Sábado ---
    sat_sessions = [sprint, qualy] if (is_sprint and sprint) else [qualy]
    sat_sub = "Carrera Sprint y clasificación oficial" if is_sprint else "Parrilla de salida oficial (Q1, Q2 y Q3)"
    sat_date = qualy.get("date_es") or _fmt_date_es(race_meta.get("Qualifying", {}).get("date"))
    fp3_note = ""
    if not is_sprint and fp3.get("results"):
        top_fp3 = fp3["results"][0]
        fp3_note = f"Contexto FP3: {top_fp3['name']} ({top_fp3['code']}) lideró el último libre con {top_fp3['time_display']}."
    saturday_event = {
        **base_meta,
        "block": "sabado",
        "block_label": "Sábado de clasificación",
        "kicker": f"F1 · R{raw['round']:02d} · SÁBADO",
        "headline": f"{base_meta['event_name']}: {'Sprint y parrilla' if is_sprint else 'parrilla de salida'}",
        "subtitle": sat_sub,
        "date_label": sat_date,
        "sessions": sat_sessions,
        "context_note": fp3_note or "Parrilla definitiva y primeros puntos del fin de semana en la Sprint.",
        "spanish_focus": _spanish_snapshot(sat_sessions, spanish_cfg, None),
        "teammate_duels": _compute_teammate_duels(qualy.get("results", []), "Clasificación"),
        "standings": None,
        "lupa": None,
    }

    # --- Domingo / Carrera ---
    winner = next((r for r in race.get("results", []) if r.get("position") == 1), None)
    race_headline = (
        f"{winner['name']} gana el {base_meta['event_name']}"
        if winner else
        f"{base_meta['event_name']}: resultado de carrera"
    )
    race_date = race.get("date_es") or _fmt_date_es(race_meta.get("date"))
    race_event = {
        **base_meta,
        "block": "carrera",
        "block_label": "Carrera",
        "kicker": f"F1 · R{raw['round']:02d} · CARRERA",
        "headline": race_headline,
        "subtitle": f"Resultado oficial, españoles y estado del Mundial tras la ronda {raw['round']}",
        "date_label": race_date,
        "sessions": [race],
        "context_note": (
            f"Vuelta rápida: {lupa_data['fastest_lap']['name']} ({lupa_data['fastest_lap']['time']}, v. {lupa_data['fastest_lap']['lap']})."
            if lupa_data.get("fastest_lap") else ""
        ),
        "spanish_focus": _spanish_snapshot([race], spanish_cfg, standings),
        "teammate_duels": [],
        "standings": standings,
        "lupa": {
            "fastest_lap": lupa_data.get("fastest_lap"),
            "biggest_gainers": lupa_data.get("biggest_gainers", [])[:3],
        },
    }

    # --- Lunes / La lupa ---
    lupa_event = {
        **base_meta,
        "block": "lupa",
        "block_label": "La lupa del lunes",
        "kicker": f"F1 · R{raw['round']:02d} · LA LUPA",
        "headline": f"Claves y estrategia del {base_meta['event_name']}",
        "subtitle": "Compuestos, paradas en cajón, remontadas y duelos entre compañeros",
        "date_label": f"Edición post-GP · {base_meta['season']}",
        "sessions": [],
        "context_note": "Lectura fría con datos verificados de Jolpica y OpenF1. Sin ruido.",
        "spanish_focus": _spanish_snapshot([qualy, race], spanish_cfg, standings),
        "teammate_duels": lupa_data.get("teammate_duels_race", []),
        "standings": None,
        "lupa": lupa_data,
    }

    return {
        "viernes": friday_event,
        "sabado": saturday_event,
        "carrera": race_event,
        "lupa": lupa_event,
    }
