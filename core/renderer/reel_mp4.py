from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from core.config import CONTENT_DIR, PALETTE, PHOTO_MODE

CANVAS_W = 1080
CANVAS_H = 1920

PAPER = PALETTE.get("paper", "#F6F2E9")
CARD_BG = PALETTE.get("card", "#FBF8F2")
INK = PALETTE.get("ink", "#181615")
MUTED = PALETTE.get("muted", "#6B655D")
ACCENT = PALETTE.get("accent", "#B33A22")
LINE = PALETTE.get("line", "#D8D0C2")
SHADOW = "#E5DDD0"

SLIDE_FILENAMES = [
    ("slide_01_portada.png", "portada"),
    ("slide_02_mvp.png", "mvp"),
    ("slide_03_quinteto.png", "quinteto"),
    ("slide_04_lideres.png", "lideres"),
    ("slide_05_marcadores.png", "marcadores"),
    ("slide_06_tabla_agenda.png", "agenda"),
]


def _find_font(candidates: list[str], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for family in candidates:
        try:
            proc = subprocess.run(
                ["fc-match", "-f", "%{file}", family],
                capture_output=True,
                text=True,
                timeout=3,
            )
            fpath = (proc.stdout or "").strip()
            if fpath and Path(fpath).is_file():
                return ImageFont.truetype(fpath, size=size)
        except Exception:
            continue

    font_root = Path("/usr/share/fonts")
    if font_root.exists():
        for family in candidates:
            key = family.lower().replace(" ", "").replace("-", "")
            for ext in ("*.ttf", "*.otf"):
                for p in font_root.rglob(ext):
                    stem = p.stem.lower().replace(" ", "").replace("-", "")
                    if key in stem:
                        try:
                            return ImageFont.truetype(str(p), size=size)
                        except Exception:
                            continue
    return ImageFont.load_default()


def _load_fonts() -> dict[str, ImageFont.FreeTypeFont | ImageFont.ImageFont]:
    serif_bold = ["Liberation Serif:bold", "DejaVu Serif:bold", "Georgia:bold"]
    sans_bold = ["Liberation Sans:bold", "DejaVu Sans:bold", "Inter:bold"]
    sans_reg = ["Liberation Sans", "DejaVu Sans", "Inter"]
    return {
        "eyebrow": _find_font(sans_bold, 28),
        "date": _find_font(sans_reg, 26),
        "title": _find_font(serif_bold, 52),
        "pill": _find_font(sans_bold, 24),
        "caption": _find_font(sans_bold, 29),
        "footer": _find_font(sans_reg, 23),
    }


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> str:
    txt = " ".join((text or "").split())
    if not txt:
        return ""
    if draw.textlength(txt, font=font) <= max_w:
        return txt
    while len(txt) > 3 and draw.textlength(txt + "…", font=font) > max_w:
        txt = txt[:-1].rstrip()
    return txt + "…"


def _format_date_es(slate_date: str) -> str:
    parts = (slate_date or "").split("-")
    if len(parts) == 3:
        return f"{parts[2]}/{parts[1]}/{parts[0]}"
    return slate_date


def _detect_tz_label(edition: dict) -> str:
    upcoming = edition.get("upcoming_cet") or []
    if any("CEST" in str(u.get("tipoff_cet", "")) for u in upcoming if isinstance(u, dict)):
        return "CEST"
    if upcoming:
        return "CET"
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Madrid")).strftime("%Z") or "CET"


def _slide_meta(edition: dict, key: str) -> tuple[str, str]:
    games = edition.get("games") or []
    mvp = edition.get("mvp") if isinstance(edition.get("mvp"), dict) else {}
    signals = edition.get("signals") or []
    upcoming = edition.get("upcoming_cet") or []
    tz_label = _detect_tz_label(edition)

    if key == "portada":
        return "Resumen de la jornada", f"{len(games)} partidos finalizados · Temporada 2026-27"
    if key == "mvp":
        name = str(mvp.get("short_name") or mvp.get("name") or "Destacado")
        chunks = []
        for field, label in (("pts", "PTS"), ("reb", "REB"), ("ast", "AST")):
            val = mvp.get(field)
            if val is not None:
                chunks.append(f"{val} {label}")
        line = f"MVP: {name}" + (f" · {' · '.join(chunks)}" if chunks else "")
        return "MVP y duelo clave", line
    if key == "quinteto":
        q_len = len(edition.get("quinteto") or [])
        return "Quinteto de la noche", f"{q_len} actuaciones destacadas según índice de la jornada"
    if key == "lideres":
        if signals and isinstance(signals[0], dict):
            tag = str(signals[0].get("tag") or "Líder")
            hero = str(signals[0].get("hero") or "").strip()
            hero_sub = str(signals[0].get("hero_sub") or "").strip()
            detail = " ".join(x for x in (hero, hero_sub) if x)
            return "Líderes y señales", f"{tag}: {detail}" if detail else f"{len(signals)} señales verificadas"
        return "Líderes y señales", f"{len(signals)} señales estadísticas de la noche"
    if key == "marcadores":
        return "Marcadores finales", f"{len(games)} resultados oficiales comprobados"
    return f"Tabla y agenda {tz_label}", f"Próxima jornada: {len(upcoming)} partidos en horario {tz_label}"


def _render_frame(
    slide_path: Path,
    title: str,
    caption: str,
    date_label: str,
    idx: int,
    total: int,
    fonts: dict,
    out_path: Path,
) -> None:
    canvas = Image.new("RGB", (CANVAS_W, CANVAS_H), PAPER)
    draw = ImageDraw.Draw(canvas)

    margin_x = 52
    inner_w = CANVAS_W - 2 * margin_x

    # Franja superior editorial
    draw.rectangle((0, 0, CANVAS_W, 12), fill=ACCENT)
    draw.text((margin_x, 58), "EL ACTA · NBA", font=fonts["eyebrow"], fill=ACCENT)

    date_w = draw.textlength(date_label, font=fonts["date"])
    draw.text((CANVAS_W - margin_x - date_w, 60), date_label, font=fonts["date"], fill=MUTED)
    draw.line((margin_x, 108, CANVAS_W - margin_x, 108), fill=LINE, width=2)

    pill_text = f"{idx} / {total}"
    pill_w = int(draw.textlength(pill_text, font=fonts["pill"])) + 34
    pill_h = 44
    pill_x0 = CANVAS_W - margin_x - pill_w
    pill_y0 = 138
    draw.rounded_rectangle(
        (pill_x0, pill_y0, pill_x0 + pill_w, pill_y0 + pill_h),
        radius=22,
        fill=CARD_BG,
        outline=LINE,
        width=2,
    )
    tw = draw.textlength(pill_text, font=fonts["pill"])
    draw.text((pill_x0 + (pill_w - tw) / 2, pill_y0 + 9), pill_text, font=fonts["pill"], fill=INK)

    title_fit = _fit_text(draw, title, fonts["title"], inner_w - pill_w - 24)
    draw.text((margin_x, 128), title_fit, font=fonts["title"], fill=INK)

    # Marco central para lámina 4:5 (exactamente 976×1220, sin recorte)
    stage_x, stage_y = margin_x, 224
    stage_w, stage_h = inner_w, 1288
    with Image.open(slide_path) as im:
        slide = im.convert("RGB")
        sw, sh = slide.size
        scale = min((stage_w - 16) / sw, (stage_h - 16) / sh)
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        resized = slide.resize((nw, nh), Image.Resampling.LANCZOS)

    fx = stage_x + (stage_w - nw) // 2
    fy = stage_y + (stage_h - nh) // 2
    draw.rectangle((fx + 8, fy + 10, fx + nw + 8, fy + nh + 10), fill=SHADOW)
    draw.rectangle((fx - 2, fy - 2, fx + nw + 2, fy + nh + 2), fill=CARD_BG, outline=LINE, width=2)
    canvas.paste(resized, (fx, fy))

    # Zona inferior (margen seguro para Reels / Shorts / TikTok)
    bar_y = 1564
    bar_h = 8
    draw.rounded_rectangle((margin_x, bar_y, margin_x + inner_w, bar_y + bar_h), radius=4, fill=LINE)
    prog_w = max(24, int(inner_w * (idx / total)))
    draw.rounded_rectangle((margin_x, bar_y, margin_x + prog_w, bar_y + bar_h), radius=4, fill=ACCENT)

    cap_fit = _fit_text(draw, caption, fonts["caption"], inner_w)
    cap_w = draw.textlength(cap_fit, font=fonts["caption"])
    draw.text(((CANVAS_W - cap_w) / 2, 1602), cap_fit, font=fonts["caption"], fill=INK)

    credit_tail = " · Retratos CC/Wikimedia" if PHOTO_MODE == "wikimedia" else ""
    footer = f"El Acta · Datos NBA{credit_tail}"
    foot_fit = _fit_text(draw, footer, fonts["footer"], inner_w)
    foot_w = draw.textlength(foot_fit, font=fonts["footer"])
    draw.text(((CANVAS_W - foot_w) / 2, 1660), foot_fit, font=fonts["footer"], fill=MUTED)

    canvas.save(out_path, format="PNG", optimize=True)


def build_reel_mp4(
    slate_date: str,
    slide_seconds: float = 3.2,
    fade_seconds: float = 0.4,
    transition: str = "smoothleft",
    fps: int = 30,
    keep_frames: bool = False,
) -> Path:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("No se encontró 'ffmpeg' en PATH.")
    if fade_seconds <= 0 or fade_seconds >= slide_seconds / 2:
        raise ValueError("fade_seconds debe ser > 0 y menor que la mitad de slide_seconds.")

    edition_dir = CONTENT_DIR / "nba" / slate_date
    edition_path = edition_dir / "edition.json"
    social_dir = edition_dir / "social"
    if not edition_path.exists():
        raise FileNotFoundError(f"No existe {edition_path}")

    edition = json.loads(edition_path.read_text(encoding="utf-8"))
    slides: list[tuple[Path, str]] = []
    missing: list[str] = []
    for fname, key in SLIDE_FILENAMES:
        p = social_dir / fname
        if p.exists():
            slides.append((p, key))
        else:
            missing.append(fname)

    if len(slides) < 2:
        raise FileNotFoundError(f"Se necesitan al menos 2 láminas en {social_dir}; faltan: {missing}")
    if missing:
        print(f"[AVISO] Faltan láminas y se omitirán: {', '.join(missing)}")

    fonts = _load_fonts()
    date_label = _format_date_es(edition.get("slate_date") or slate_date)
    out_mp4 = social_dir / "reel_9x16.mp4"
    tmp_mp4 = social_dir / ".reel_9x16.tmp.mp4"

    with tempfile.TemporaryDirectory(prefix="el_acta_reel_") as td:
        tmp_dir = Path(td)
        frame_paths: list[Path] = []
        total = len(slides)
        for idx, (spath, key) in enumerate(slides, 1):
            title, caption = _slide_meta(edition, key)
            fp = tmp_dir / f"frame_{idx:02d}.png"
            _render_frame(spath, title, caption, date_label, idx, total, fonts, fp)
            frame_paths.append(fp)

        if keep_frames:
            dbg_dir = social_dir / "_reel_frames"
            dbg_dir.mkdir(parents=True, exist_ok=True)
            for fp in frame_paths:
                shutil.copy2(fp, dbg_dir / fp.name)

        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        for fp in frame_paths:
            cmd.extend(["-loop", "1", "-t", f"{slide_seconds:.2f}", "-framerate", str(fps), "-i", str(fp)])

        filters = [
            f"[{i}:v]scale={CANVAS_W}:{CANVAS_H},setsar=1,format=yuv420p,fps={fps},settb=AVTB[v{i}]"
            for i in range(total)
        ]
        prev = "v0"
        step = slide_seconds - fade_seconds
        for k in range(1, total):
            offset = k * step
            out_label = "vout" if k == total - 1 else f"x{k}"
            filters.append(
                f"[{prev}][v{k}]xfade=transition={transition}:duration={fade_seconds:.2f}:offset={offset:.2f}[{out_label}]"
            )
            prev = out_label

        cmd.extend([
            "-filter_complex", ";".join(filters),
            "-map", "[vout]",
            "-c:v", "libx264",
            "-preset", "medium",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-r", str(fps),
            "-an",
            str(tmp_mp4),
        ])

        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            tmp_mp4.unlink(missing_ok=True)
            err = (proc.stderr or "").strip()[-800:]
            raise RuntimeError(f"FFmpeg falló (rc={proc.returncode}): {err}")

    os.replace(tmp_mp4, out_mp4)
    size_mb = out_mp4.stat().st_size / (1024 * 1024)
    print(f"OK reel generado: {out_mp4} ({size_mb:.2f} MB)")

    if shutil.which("ffprobe"):
        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate:format=duration",
                "-of", "default=noprint_wrappers=1",
                str(out_mp4),
            ],
            capture_output=True,
            text=True,
        )
        if probe.returncode == 0:
            print(probe.stdout.strip())
    return out_mp4


def main() -> int:
    parser = argparse.ArgumentParser(description="Generar vídeo vertical 9:16 (MP4 H.264) desde las láminas 4:5.")
    parser.add_argument("--date", required=True, help="Fecha de la jornada YYYY-MM-DD")
    parser.add_argument("--slide-seconds", type=float, default=3.2)
    parser.add_argument("--fade-seconds", type=float, default=0.4)
    parser.add_argument("--transition", default="smoothleft")
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--keep-frames", action="store_true")
    args = parser.parse_args()

    build_reel_mp4(
        slate_date=args.date,
        slide_seconds=args.slide_seconds,
        fade_seconds=args.fade_seconds,
        transition=args.transition,
        fps=args.fps,
        keep_frames=args.keep_frames,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
