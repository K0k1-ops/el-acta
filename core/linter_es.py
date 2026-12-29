from __future__ import annotations

import re
import sys
from pathlib import Path

from core.config import NBA_DIR

VOICE_MD_PATH = NBA_DIR / "voice.md"

EXTRA_BANNED_PATTERNS = [
    r"no\s+solo\b[^.;\n]{1,80}\bsino\s+también\b",
    r"\bcabe\s+destacar\b",
    r"\bes\s+importante\s+(?:señalar|destacar|recordar)\b",
    r"\ben\s+conclusión\b",
    r"\ben\s+definitiva\b",
    r"\ben\s+resumen\b",
    r"\bsin\s+lugar\s+a\s+dudas\b",
    r"\bde\s+infarto\b",
    r"\bno\s+dejó\s+indiferente\b",
    r"\bpara\s+el\s+recuerdo\b",
    r"\bdio\s+un\s+golpe\s+sobre\s+la\s+mesa\b",
    r"\bse\s+vistió\s+de\s+héroe\b",
    r"\buna\s+montaña\s+rusa\b",
    r"\bauténtica\s+locura\b",
    r"\bverdadero\s+recital\b",
    r"\bpura\s+magia\b",
    r"\bmasterclass\b",
    r"\bpartidazo\b",
    r"\bvibrante\s+encuentro\b",
    r"\bdesplegó\s+todo\s+su\s+arsenal\b",
    r"\bbrilló\s+con\s+luz\s+propia\b",
    r"\bdejó\s+claro\s+por\s+qué\b",
    r"\bdemostró\s+una\s+vez\s+más\b",
    r"\bduelo\s+de\s+titanes\b",
    r"\bespectáculo\s+total\b",
    r"\bdejó\s+huella\b",
    r"\bimparable\b",
    r"\b(gmsc|game\s*score|mvp_score|win_bonus)\b",
]

NON_ADVERB_MENTE = {
    "mente", "clemente", "demente", "vehemente", "simiente", "presente", "ausente",
}

EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001F5FF"
    "\U0001F600-\U0001F64F"
    "\U0001F680-\U0001F6FF"
    "\U0001F700-\U0001F77F"
    "\U0001F900-\U0001F9FF"
    "\U0001FA70-\U0001FAFF"
    "\u2600-\u26FF"
    "\u2700-\u27BF"
    "]+",
    flags=re.UNICODE,
)


def load_voice_blacklist(path: Path = VOICE_MD_PATH) -> list[str]:
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    m = re.search(r"##\s*Diccionario negro.*?(?=\n##\s|\Z)", text, flags=re.IGNORECASE | re.DOTALL)
    if not m:
        return []
    phrases = re.findall(r'"([^"]+)"', m.group(0))
    return [p.strip() for p in phrases if p.strip()]


def _phrase_to_regex(phrase: str) -> str:
    escaped = re.escape(phrase)
    # Permitir "..." de plantillas como "no solo..., sino también..."
    escaped = escaped.replace(re.escape("..."), r"[^.;\n]{1,80}")
    return escaped


def lint_text(text: str, label: str = "texto", is_social: bool = False) -> dict:
    errors: list[str] = []
    warnings: list[str] = []

    compiled_patterns: list[tuple[str, re.Pattern]] = []
    seen_src: set[str] = set()

    for phrase in load_voice_blacklist():
        rx = _phrase_to_regex(phrase)
        if rx not in seen_src:
            seen_src.add(rx)
            compiled_patterns.append((phrase, re.compile(rx, re.IGNORECASE)))
    for pat in EXTRA_BANNED_PATTERNS:
        if pat not in seen_src:
            seen_src.add(pat)
            compiled_patterns.append((pat, re.compile(pat, re.IGNORECASE)))

    for raw_name, pat in compiled_patterns:
        hit = pat.search(text)
        if hit:
            errors.append(f"[{label}] Frase prohibida/IA detectada: '{hit.group(0)}' (regla: {raw_name})")

    # Exclamaciones
    excls = text.count("!")
    if excls > 1:
        errors.append(f"[{label}] Exceso de exclamaciones ({excls}); máximo permitido: 1.")
    elif excls == 1:
        warnings.append(f"[{label}] Contiene 1 signo de exclamación; revisar si aporta valor real.")

    # Emojis
    emojis = EMOJI_RE.findall(text)
    emoji_count = sum(len(chunk) for chunk in emojis)
    if not is_social and emoji_count > 0:
        errors.append(f"[{label}] Emojis no permitidos en texto sobrio ({emoji_count}).")
    elif is_social and emoji_count > 2:
        warnings.append(f"[{label}] Demasiados emojis para el tono editorial ({emoji_count}).")

    # Adverbios en -mente
    mente_hits = [
        w for w in re.findall(r"\b[a-záéíóúüñ]{5,}mente\b", text, flags=re.IGNORECASE)
        if w.lower() not in NON_ADVERB_MENTE
    ]
    if len(mente_hits) > 2:
        warnings.append(f"[{label}] Exceso de adverbios en '-mente': {', '.join(mente_hits[:5])}")

    # Frases excesivamente largas (ignorando líneas cortas de lista o encabezados)
    prose_lines = [
        ln.strip()
        for ln in text.splitlines()
        if ln.strip() and not ln.strip().startswith(("#", "-", "•", "*", "|", "["))
    ]
    sentences = [
        s.strip()
        for ln in prose_lines
        for s in re.split(r"(?<=[.!?])\s+", ln)
        if s.strip()
    ]
    long_sents = [s for s in sentences if len(s.split()) > 36]
    if long_sents:
        warnings.append(f"[{label}] {len(long_sents)} frase(s) de más de 36 palabras; conviene cortar.")

    # 3 frases seguidas empezando con la misma palabra
    starts = [re.findall(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]+", s) for s in sentences]
    first_words = [w[0].lower() for w in starts if w]
    for i in range(len(first_words) - 2):
        if first_words[i] == first_words[i + 1] == first_words[i + 2]:
            warnings.append(f"[{label}] Repetición de inicio de frase: '{first_words[i]}' 3 veces seguidas.")
            break

    # Puntuación de limpieza editorial
    score = max(0, 100 - len(errors) * 25 - len(warnings) * 5)
    return {
        "label": label,
        "passed": len(errors) == 0,
        "score": score,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("Uso: python -m core.linter_es <archivo_texto> [más_archivos...]")
        return 2
    failed = False
    for p_str in sys.argv[1:]:
        p = Path(p_str)
        is_soc = any(k in p.name.lower() for k in ("social", "caption", "telegram", "thread"))
        res = lint_text(p.read_text(encoding="utf-8"), label=p.name, is_social=is_soc)
        status = "PASS" if res["passed"] else "FAIL"
        print(f"{status} {p.name} (limpieza: {res['score']}/100)")
        for e in res["errors"]:
            print(f"  ERROR: {e}")
        for w in res["warnings"]:
            print(f"  AVISO: {w}")
        if not res["passed"]:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
