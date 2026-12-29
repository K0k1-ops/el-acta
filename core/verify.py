from __future__ import annotations

import json
import re
import sys
from pathlib import Path

FORBIDDEN_METRICS_RE = re.compile(
    r"\b(gmsc|game\s*score|mvp_score|win_bonus|índice)\b",
    re.IGNORECASE,
)

# Se eliminan antes de auditar números estadísticos para evitar falsos positivos de formato
IGNORE_PATTERNS = [
    re.compile(r"^\s*\[\d{1,2}/\d{1,2}\]\s*", re.MULTILINE),  # etiquetas hilo [1/4]
    re.compile(r"^\s*\d{1,2}/\d{1,2}\.\s+", re.MULTILINE),   # etiquetas hilo 1/4.
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),                     # fecha ISO
    re.compile(r"\b20\d{2}-(?:\d{2}|\d{4})\b"),               # temporada 2026-27
    re.compile(
        r"\b\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|"
        r"agosto|septiembre|octubre|noviembre|diciembre)(?:\s+de\s+\d{4})?\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d{1,2}:\d{2}(?:\s*CES?T|\s*min)?\b", re.IGNORECASE),  # horas / minutos MM:SS
    re.compile(r"\b3[Pp]\b"),                                  # etiqueta triples 3P
    re.compile(r"\b2\s*vs?\s*2\b", re.IGNORECASE),             # etiqueta 2 vs 2
    re.compile(r"\b[Tt]op\s+(?:3|5|6|8|10)\b"),                # etiqueta Top 10
    re.compile(r"\b[ÚL]10\b"),                                 # cabecera Ú10 / L10
    re.compile(r"\b4:5\b"),                                    # relación de aspecto
    re.compile(r"#[A-Za-zÁÉÍÓÚáéíóúÜüÑñ0-9_]+"),             # hashtags
]

TRIPLE_RE = re.compile(r"(?<!\d)(\d{1,2})-(\d{1,2})-(\d{1,2})(?!\d)")
SPLIT_RE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)")
DASH_PAIR_RE = re.compile(r"(?<!\d)(\d{1,3})\s*[-–]\s*(\d{1,3})(?!\d)")
STREAK_RE = re.compile(r"\b([WLGP])(\d{1,2})\b")
NUM_RE = re.compile(r"(?<![A-Za-z0-9_])([+\-−]?\d+(?:[.,]\d+)?)(%?)")


def _add_num(target_ints: set[int], target_floats: set[float], val) -> None:
    if val is None or isinstance(val, bool):
        return
    try:
        f = float(str(val).replace(",", ".").replace("−", "-").replace("%", "").strip())
    except ValueError:
        return
    target_floats.add(round(f, 1))
    target_floats.add(round(abs(f), 1))
    if f.is_integer():
        target_ints.add(int(f))
        target_ints.add(abs(int(f)))


def _harvest_free_numbers(text: str, ints: set[int], floats: set[float], splits: set[str], pairs: set[str]) -> None:
    if not text:
        return
    for m in SPLIT_RE.finditer(text):
        splits.add(f"{int(m.group(1))}/{int(m.group(2))}")
    for m in DASH_PAIR_RE.finditer(text):
        a, b = int(m.group(1)), int(m.group(2))
        pairs.add(f"{a}-{b}")
        pairs.add(f"{b}-{a}")
    for m in NUM_RE.finditer(text):
        _add_num(ints, floats, m.group(1))


def build_fact_bank(edition: dict) -> dict:
    ints: set[int] = set()
    floats: set[float] = set()
    splits: set[str] = set()
    pairs: set[str] = set()
    triples: set[str] = set()
    streaks: set[str] = set()

    games = edition.get("games") or []
    upcoming = edition.get("upcoming_cet") or []
    _add_num(ints, floats, len(games))
    _add_num(ints, floats, len(upcoming))

    # Fechas y cabecera
    sdate = str(edition.get("slate_date") or "")
    for tok in sdate.split("-"):
        if tok.isdigit():
            ints.add(int(tok))

    def _add_player(p: dict | None) -> None:
        if not isinstance(p, dict):
            return
        for k in ("pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "tpm", "tpa", "ftm", "fta", "plus_minus"):
            _add_num(ints, floats, p.get(k))
        for k in ("fg_pct", "tp_pct"):
            _add_num(ints, floats, p.get(k))
        for k in ("fg", "tp", "ft"):
            val = str(p.get(k) or "")
            if "/" in val:
                parts = val.split("/", 1)
                if parts[0].isdigit() and parts[1].isdigit():
                    splits.add(f"{int(parts[0])}/{int(parts[1])}")
        if p.get("pts") is not None and p.get("reb") is not None and p.get("ast") is not None:
            triples.add(f"{int(p['pts'])}-{int(p['reb'])}-{int(p['ast'])}")
        sline = str(p.get("score_line") or "")
        if "-" in sline:
            a, b = sline.split("-", 1)
            if a.isdigit() and b.isdigit():
                pairs.add(f"{int(a)}-{int(b)}")
                pairs.add(f"{int(b)}-{int(a)}")

    for g in games:
        a_sc = int(g.get("away_score") or 0)
        h_sc = int(g.get("home_score") or 0)
        margin = int(g.get("margin") if g.get("margin") is not None else abs(a_sc - h_sc))
        _add_num(ints, floats, a_sc)
        _add_num(ints, floats, h_sc)
        _add_num(ints, floats, margin)
        _add_num(ints, floats, g.get("away_fg_pct"))
        _add_num(ints, floats, g.get("home_fg_pct"))
        pairs.add(f"{a_sc}-{h_sc}")
        pairs.add(f"{h_sc}-{a_sc}")
        for p in (g.get("away_top2") or []) + (g.get("home_top2") or []):
            _add_player(p)

    _add_player(edition.get("mvp"))
    _add_player(edition.get("runner_up"))
    for p in edition.get("quinteto") or []:
        _add_player(p)
    for p in edition.get("top_performances") or []:
        _add_player(p)

    for s in edition.get("signals") or []:
        _harvest_free_numbers(str(s.get("hero") or ""), ints, floats, splits, pairs)
        _harvest_free_numbers(str(s.get("hero_sub") or ""), ints, floats, splits, pairs)
        _harvest_free_numbers(str(s.get("subtitle") or ""), ints, floats, splits, pairs)

    standings = edition.get("standings") or {}
    for conf in ("east", "west"):
        for r in standings.get(conf) or []:
            for k in ("rank", "w", "l", "rank_delta", "prev_rank", "diff"):
                _add_num(ints, floats, r.get(k))
            gb = r.get("gb")
            if gb not in (None, "—", "-"):
                _add_num(ints, floats, gb)
            w, l = r.get("w"), r.get("l")
            if w is not None and l is not None:
                pairs.add(f"{int(w)}-{int(l)}")
            l10 = str(r.get("l10") or "")
            if "-" in l10:
                a, b = l10.split("-", 1)
                if a.isdigit() and b.isdigit():
                    pairs.add(f"{int(a)}-{int(b)}")
                    ints.add(int(a))
                    ints.add(int(b))
            st = str(r.get("streak") or "").upper()
            if len(st) >= 2 and st[0] in {"W", "L"} and st[1:].isdigit():
                n = int(st[1:])
                streaks.add(f"{st[0]}{n}")
                streaks.add(f"{'G' if st[0] == 'W' else 'P'}{n}")
                ints.add(n)

    for u in upcoming:
        t = str(u.get("date_es") or "")
        for tok in t.split("/"):
            if tok.isdigit():
                ints.add(int(tok))

    return {
        "ints": ints,
        "floats": floats,
        "splits": splits,
        "pairs": pairs,
        "triples": triples,
        "streaks": streaks,
    }


def verify_edition_integrity(edition: dict) -> list[str]:
    issues: list[str] = []
    games = edition.get("games") or []
    mvp = edition.get("mvp")
    quinteto = edition.get("quinteto") or []

    for g in games:
        a = int(g.get("away_score") or 0)
        h = int(g.get("home_score") or 0)
        if g.get("margin") is not None and int(g["margin"]) != abs(a - h):
            issues.append(f"INTEGRIDAD: margen inconsistente en {g.get('away')} vs {g.get('home')}.")
        expected_win = g.get("home") if h > a else g.get("away")
        if g.get("winner") and g["winner"] != expected_win:
            issues.append(f"INTEGRIDAD: ganador inconsistente en {g.get('away')} vs {g.get('home')}.")

    if games and mvp:
        if not mvp.get("won"):
            issues.append(f"INTEGRIDAD: el MVP ({mvp.get('name')}) no pertenece a un equipo ganador.")

    if len(quinteto) == 5:
        pids = [p.get("person_id") for p in quinteto]
        if len(set(pids)) != 5:
            issues.append("INTEGRIDAD: el Quinteto Ideal contiene jugadores duplicados.")

    return issues


def _scrub_ignored(text: str) -> str:
    clean = text
    for pat in IGNORE_PATTERNS:
        clean = pat.sub(" ", clean)
    return clean


def verify_text(text: str, edition: dict, label: str = "texto") -> dict:
    errors: list[str] = []
    checked = 0
    bank = build_fact_bank(edition)

    # 1. Prohibir fuga de métricas internas de selección
    for m in FORBIDDEN_METRICS_RE.finditer(text):
        errors.append(f"[{label}] Métrica prohibida en texto público: '{m.group(0)}'")

    # 1b. Validar fechas DD/MM de agenda contra edition.json antes de limpiar HH:MM CET
    allowed_dates: set[str] = set()
    for u in edition.get("upcoming_cet") or []:
        ds = str(u.get("date_es") or "").strip()
        if "/" in ds:
            d_p, m_p = ds.split("/", 1)
            if d_p.isdigit() and m_p.isdigit():
                allowed_dates.add(f"{int(d_p)}/{int(m_p)}")
    sdate = str(edition.get("slate_date") or "")
    if len(sdate) == 10 and sdate[4] == "-" and sdate[7] == "-":
        allowed_dates.add(f"{int(sdate[8:10])}/{int(sdate[5:7])}")

    agenda_dt_re = re.compile(
        r"\b(\d{1,2})/(\d{1,2})(?=\s*(?:·|\||a\s+las)?\s*(?:\d{1,2}:\d{2}(?:\s*CES?T)?|CES?T)\b)",
        re.IGNORECASE,
    )

    def _consume_agenda_date(m: re.Match) -> str:
        nonlocal checked
        checked += 1
        tok = f"{int(m.group(1))}/{int(m.group(2))}"
        if tok not in allowed_dates:
            errors.append(f"[{label}] Fecha de agenda no verificada: '{m.group(0)}'")
        return " "

    work = agenda_dt_re.sub(_consume_agenda_date, text)

    # 2. Limpiar patrones estructurales no estadísticos
    work = _scrub_ignored(work)

    # 3. Validar triples tipo PTS-REB-AST (p. ej. 32-1-4)
    def _consume_triple(m: re.Match) -> str:
        nonlocal checked
        checked += 1
        tok = f"{int(m.group(1))}-{int(m.group(2))}-{int(m.group(3))}"
        if tok not in bank["triples"]:
            errors.append(f"[{label}] Línea triple no verificada: '{m.group(0)}'")
        return " "

    work = TRIPLE_RE.sub(_consume_triple, work)

    # 4. Validar tiros X/Y (TC, 3P, TL)
    def _consume_split(m: re.Match) -> str:
        nonlocal checked
        checked += 1
        tok = f"{int(m.group(1))}/{int(m.group(2))}"
        if tok not in bank["splits"]:
            errors.append(f"[{label}] Tiro/split no verificado: '{m.group(0)}'")
        return " "

    work = SPLIT_RE.sub(_consume_split, work)

    # 5. Validar marcadores y balances X-Y
    def _consume_pair(m: re.Match) -> str:
        nonlocal checked
        checked += 1
        tok = f"{int(m.group(1))}-{int(m.group(2))}"
        if tok not in bank["pairs"]:
            errors.append(f"[{label}] Marcador/balance no verificado: '{m.group(0)}'")
        return " "

    work = DASH_PAIR_RE.sub(_consume_pair, work)

    # 6. Validar rachas tipo W4 / G4 / L2 / P2
    def _consume_streak(m: re.Match) -> str:
        nonlocal checked
        checked += 1
        tok = f"{m.group(1)}{int(m.group(2))}"
        if tok not in bank["streaks"]:
            errors.append(f"[{label}] Racha no verificada: '{m.group(0)}'")
        return " "

    work = STREAK_RE.sub(_consume_streak, work)

    # 7. Validar cada cifra suelta restante (entero o decimal)
    for m in NUM_RE.finditer(work):
        raw = m.group(1)
        norm = raw.replace(",", ".").replace("−", "-")
        try:
            f = float(norm)
        except ValueError:
            continue
        checked += 1
        r1 = round(f, 1)
        r1_abs = round(abs(f), 1)
        ok = (
            r1 in bank["floats"]
            or r1_abs in bank["floats"]
            or (f.is_integer() and (int(f) in bank["ints"] or abs(int(f)) in bank["ints"]))
        )
        if not ok:
            errors.append(f"[{label}] Cifra no encontrada en edition.json: '{raw}{m.group(2)}'")

    return {
        "label": label,
        "passed": len(errors) == 0,
        "checked_tokens": checked,
        "errors": errors,
    }


def main() -> int:
    if len(sys.argv) < 3:
        print("Uso: python -m core.verify <edition.json> <archivo_texto> [más_archivos...]")
        return 2
    edition = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    integ = verify_edition_integrity(edition)
    failed = bool(integ)
    for err in integ:
        print(f"FAIL {err}")

    for p_str in sys.argv[2:]:
        p = Path(p_str)
        res = verify_text(p.read_text(encoding="utf-8"), edition, label=p.name)
        status = "PASS" if res["passed"] else "FAIL"
        print(f"{status} {p.name} ({res['checked_tokens']} cifras verificadas)")
        for e in res["errors"]:
            print(f"  - {e}")
        if not res["passed"]:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
