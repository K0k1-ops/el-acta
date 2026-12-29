from __future__ import annotations

import json
from pathlib import Path

from core.linter_es import lint_text
from core.verify import verify_text

edition_path = Path("content/nba/2026-12-28/edition.json")
edition = json.loads(edition_path.read_text(encoding="utf-8"))

# 1. verify.py debe cazar cifras inventadas, marcadores falsos y fuga de GmSc
bad_num = "Brandon Williams anotó 78 puntos con 99,5% en tiros y PHX ganó 112-88. GmSc 41.2."
res_v = verify_text(bad_num, edition, label="prueba_falsa")
assert not res_v["passed"], "verify.py no bloqueó cifras falsas!"
assert any("78" in e for e in res_v["errors"]), f"Falta detección 78: {res_v['errors']}"
assert any("112-88" in e for e in res_v["errors"]), f"Falta detección 112-88: {res_v['errors']}"
assert any("GmSc" in e or "gmsc" in e.lower() for e in res_v["errors"]), f"Falta detección GmSc: {res_v['errors']}"

# 2. linter_es.py debe cazar frases del diccionario negro y muletillas de IA
bad_prose = "En un vibrante encuentro, cabe destacar que no solo anotó mucho, sino también defendió. ¡Partidazo!"
res_l = lint_text(bad_prose, label="prueba_ia", is_social=False)
assert not res_l["passed"], "linter_es.py no bloqueó clichés IA!"
assert len(res_l["errors"]) >= 3, f"Se esperaban >= 3 errores IA, salieron: {res_l['errors']}"

print("OK TEST verify.py:", len(res_v["errors"]), "errores cazados en texto manipulado.")
print("OK TEST linter_es.py:", len(res_l["errors"]), "errores cazados en texto IA.")

# 3. Fecha de agenda real debe pasar; fecha inventada debe bloquearse
if edition.get("upcoming_cet"):
    real_d = edition["upcoming_cet"][0]["date_es"]
    ok_d = verify_text(f"- {real_d} 01:00 CET: BOS @ UTA", edition, label="agenda_real")
    assert ok_d["passed"], f"Rechazó fecha real de agenda {real_d}: {ok_d['errors']}"
bad_d = verify_text("- 29/02 01:00 CET: BOS @ UTA", edition, label="agenda_falsa")
assert not bad_d["passed"], "No bloqueó fecha de agenda inventada 29/02!"
print("OK TEST agenda: fecha real aceptada y 29/02 bloqueada.")
