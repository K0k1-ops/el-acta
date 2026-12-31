from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT_DIR = ROOT / "content"
NBA_DIR = ROOT / "sports" / "nba"
NBA_DATA_DIR = NBA_DIR / "data"
NBA_MEDIA_DIR = NBA_DIR / "media"
NBA_HEADSHOTS_DIR = NBA_MEDIA_DIR / "headshots"
NBA_CREDITS_PATH = NBA_MEDIA_DIR / "credits.json"

BRAND_NAME = "El Acta"
BRAND_TAGLINE = "Datos verificados, lectura fría y cero ruido."
TIMEZONE_ES = "Europe/Madrid"
TIMEZONE_NBA = "America/New_York"

# Opciones: "nba_headshot" (uniforme para pruebas locales; propiedad de la NBA),
#           "wikimedia" (licencias libres CC/PD), o "dorsal" (solo tipográfico).
PHOTO_MODE = "wikimedia"

PALETTE = {
    "paper": "#F6F2E9",
    "surface": "#EFE9DC",
    "card": "#FBF9F4",
    "court": "#ECE4D2",
    "paint": "#E1D5BC",
    "ink": "#1A1917",
    "muted": "#5C564E",
    "rule": "#D6CEBF",
    "court_line": "#B8AD97",
    "accent": "#9E2A2B",
    "positive": "#1F4D3A",
}


F1_DIR = ROOT / "sports" / "f1"
F1_DATA_DIR = F1_DIR / "data"

THEMES = {
    "nba": {
        "sport": "nba",
        "label": "NBA",
        "paper": "#F6F2E9",
        "surface": "#EFE9DC",
        "card": "#FBF9F4",
        "zone": "#ECE4D2",
        "zone_alt": "#E1D5BC",
        "ink": "#1A1917",
        "muted": "#5C564E",
        "rule": "#D6CEBF",
        "accent": "#9E2A2B",
        "positive": "#1F4D3A",
        "warn": "#9A6316",
    },
    "f1": {
        "sport": "f1",
        "label": "Fórmula 1",
        "paper": "#E6E8EB",
        "surface": "#DCDFE4",
        "card": "#F4F5F7",
        "zone": "#D4D8DE",
        "zone_alt": "#C8CED6",
        "ink": "#14161A",
        "muted": "#4B525C",
        "rule": "#C4C9D1",
        "accent": "#B81D24",
        "positive": "#1B5E4A",
        "warn": "#8A4F04",
    },
}


def get_theme(sport: str) -> dict[str, str]:
    key = (sport or "").strip().lower()
    if key not in THEMES:
        raise KeyError(f"Tema desconocido para deporte: {sport!r}")
    return dict(THEMES[key])
