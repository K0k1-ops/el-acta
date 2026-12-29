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
PHOTO_MODE = "nba_headshot"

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
