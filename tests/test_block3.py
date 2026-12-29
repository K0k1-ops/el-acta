from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path

from core.publisher.site_builder import build_site
from core.publisher.state import is_telegram_sent, mark_telegram_sent
from core.publisher.telegram import check_qa_gate, send_edition_to_telegram, split_message

# 1. QA gate debe bloquear si all_passed=False
with tempfile.TemporaryDirectory() as tmp:
    tdir = Path(tmp)
    (tdir / "editorial").mkdir(parents=True)
    (tdir / "editorial" / "qa_report.json").write_text(json.dumps({"all_passed": False}), encoding="utf-8")
    blocked = False
    try:
        check_qa_gate(tdir)
    except RuntimeError:
        blocked = True
    assert blocked, "QA gate no bloqueó qa_report.json con all_passed=False!"

# 2. Registro anti-duplicados
with tempfile.TemporaryDirectory() as tmp:
    lp = Path(tmp) / "published.json"
    assert not is_telegram_sent("2026-12-28", "-100123", path=lp)
    mark_telegram_sent("2026-12-28", "-100123", "album+caption", path=lp)
    assert is_telegram_sent("2026-12-28", "-100123", path=lp)
    assert not is_telegram_sent("2026-12-29", "-100123", path=lp)

# 3. División de mensajes largos sin perder caracteres
long_txt = "\n".join(f"Línea {i}: dato verificado." for i in range(250))
parts = split_message(long_txt, limit=1024)
assert all(len(p) <= 1024 for p in parts), "Algún chunk excede 1024 chars"
assert "\n".join(parts) == long_txt, "Se perdió contenido al dividir"

# 4. Dry-run real sobre 2026-12-28
ed_dir = Path("content/nba/2026-12-28")
if (ed_dir / "edition.json").exists():
    # Asegurar que qa_report existe antes de esta prueba (se regenera abajo en paso 10)
    pass

# 5. Constructor dist/: archivos reales (sin symlink) e integridad de enlaces
with tempfile.TemporaryDirectory() as tmp:
    out = Path(tmp) / "dist"
    info = build_site(out_dir=out, noindex=True)
    assert (out / "index.html").exists(), "Falta dist/index.html"
    assert (out / "_headers").exists(), "Falta dist/_headers"
    assert (out / "404.html").exists(), "Falta dist/404.html"
    ultima = out / "nba" / "ultima"
    assert ultima.exists() and not ultima.is_symlink(), "dist/nba/ultima debe ser carpeta real, no symlink"
    assert (ultima / "index.html").exists(), "Falta dist/nba/ultima/index.html"

    # Comprobar todos los href locales de la portada
    home_html = (out / "index.html").read_text(encoding="utf-8")
    hrefs = re.findall(r'href="\./([^"]+)"', home_html)
    assert hrefs, "No se encontraron enlaces en dist/index.html"
    for rel in hrefs:
        assert (out / rel).exists(), f"Enlace roto en portada: ./{rel}"

print("OK TEST Bloque 3: QA gate, anti-duplicados, splitter, dist/ sin symlinks y enlaces verificados.")
