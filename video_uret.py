#!/usr/bin/env python3
"""Günlük futbol maç özeti videosu ve meta verisi üretici.

Özellikler:
- Google Sheets'teki başlıksız veya başlıklı paket satırlarını okuma
  (A: ID, B: Tarih, C: Durum [ICERIK_HAZIR], E: Kısa başlık, F: Özet,
   G: Spiker metni, H: Lig + maç sonuçları bloğu)
- Varsayılan 1920x1080 (16:9 yatay) video üretimi (VIDEO_WIDTH / VIDEO_HEIGHT ile değişir)
- Ekranda maç kartları + alt bantta spiker metni (altyazı) çizimi
- Seslendirme: gTTS (from gtts import gTTS) -> espeak-ng -> sessiz MP3 yedek zinciri
- FFmpeg ile output/gunluk_ozet.mp4 ve output/meta.json üretimi
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

try:
    from gtts import gTTS  # type: ignore
except ImportError:
    gTTS = None  # type: ignore

try:
    import gspread  # type: ignore
    from google.oauth2.service_account import Credentials  # type: ignore
except ImportError:
    gspread = None  # type: ignore
    Credentials = None  # type: ignore


BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_VIDEO = OUTPUT_DIR / "gunluk_ozet.mp4"
OUTPUT_META = OUTPUT_DIR / "meta.json"

DEFAULT_WIDTH = int(os.getenv("VIDEO_WIDTH", "1920"))
DEFAULT_HEIGHT = int(os.getenv("VIDEO_HEIGHT", "1080"))
FPS = int(os.getenv("VIDEO_FPS", "30"))
LANG = os.getenv("TTS_LANG", "tr")

LEAGUE_NAMES = {
    "premier league",
    "la liga",
    "serie a",
    "bundesliga",
    "ligue 1",
    "süper lig",
    "super lig",
    "şampiyonlar ligi",
    "avrupa ligi",
}


def log(msg: str) -> None:
    print(f"[video_uret] {msg}", flush=True)


def find_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/arial.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def load_service_account_info() -> dict[str, Any] | None:
    raw = (
        os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
        or os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    )
    if not raw:
        return None
    if raw.startswith("{"):
        return json.loads(raw)
    candidate = Path(raw)
    if candidate.exists():
        return json.loads(candidate.read_text(encoding="utf-8"))
    return None


def is_header_row(row: list[str]) -> bool:
    joined = " ".join(cell.strip().lower() for cell in row[:8])
    first = row[0].strip().lower() if row else ""
    if first.startswith("fut_"):
        return False
    header_tokens = ("ev_sahibi", "deplasman", "skor", "home", "away", "durum", "paket_id")
    return any(tok in joined for tok in header_tokens)


def parse_matches_block(block_text: str, default_date: str) -> list[dict[str, str]]:
    lines = [ln.strip() for ln in block_text.splitlines() if ln.strip()]
    if not lines:
        return []

    current_league = "Günün Maçları"
    matches: list[dict[str, str]] = []

    for line in lines:
        low = line.lower()
        if low in LEAGUE_NAMES or (len(line) <= 32 and "-" not in line and not re.search(r"\d", line)):
            current_league = line
            continue

        m = re.match(r"^(.*?)\s+(\d+\s*[-–]\s*\d+)\s*(.*)$", line)
        if m:
            left = m.group(1).strip()
            score = re.sub(r"\s+", " ", m.group(2).strip())
            right = m.group(3).strip()
            matches.append(
                {
                    "lig": current_league,
                    "tarih": default_date,
                    "ev": left or "Takım A",
                    "deplasman": right or "Takım B",
                    "skor": score,
                }
            )
        else:
            matches.append(
                {
                    "lig": current_league,
                    "tarih": default_date,
                    "ev": line,
                    "deplasman": "",
                    "skor": "",
                }
            )

    return matches


def fallback_payload() -> dict[str, Any]:
    today = dt.date.today().isoformat()
    matches = [
        {
            "lig": "Günün Özeti",
            "tarih": today,
            "ev": "Ev Sahibi",
            "deplasman": "Deplasman",
            "skor": "0 - 0",
        }
    ]
    title = f"Günlük Maç Özeti ({dt.date.today().strftime('%d.%m.%Y')})"
    narration = (
        f"{dt.date.today().strftime('%d.%m.%Y')} tarihli günlük futbol maç özeti. "
        "Detaylar ve yarının programı için takipte kalın."
    )
    return {"package_id": "FALLBACK", "date": today, "title": title, "narration": narration, "matches": matches}


def load_package_from_sheets() -> dict[str, Any]:
    sheet_id = os.getenv("SHEET_ID", "").strip()
    sa_info = load_service_account_info()

    if not sheet_id or not sa_info or gspread is None or Credentials is None:
        log("Sheets bilgisi eksik veya kütüphane yok; örnek veri kullanılıyor.")
        return fallback_payload()

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    creds = Credentials.from_service_account_info(sa_info, scopes=scopes)
    client = gspread.authorize(creds)

    spreadsheet = client.open_by_key(sheet_id)
    worksheet_name = os.getenv("SHEET_WORKSHEET", "").strip()
    sheet = spreadsheet.worksheet(worksheet_name) if worksheet_name else spreadsheet.sheet1

    values = sheet.get_all_values()
    if not values:
        log("Sayfa boş; örnek veri kullanılıyor.")
        return fallback_payload()

    data_rows = values[1:] if is_header_row(values[0]) else values
    non_empty_rows = [r for r in data_rows if any(c.strip() for c in r)]
    if not non_empty_rows:
        log("Veri satırı bulunamadı; örnek veri kullanılıyor.")
        return fallback_payload()

    # C sütunu (index 2) ICERIK_HAZIR olan satırları tercih et; yoksa son satırı al
    ready_rows = [
        r for r in non_empty_rows if (len(r) > 2 and r[2].strip().upper() == "ICERIK_HAZIR")
    ]
    chosen = ready_rows[-1] if ready_rows else non_empty_rows[-1]

    def col(idx: int) -> str:
        return chosen[idx].strip() if idx < len(chosen) else ""

    pkg_id = col(0) or "PAKET"
    date_str = col(1) or dt.date.today().isoformat()
    short_title = col(4)
    summary_text = col(5)
    narration = col(6)
    matches_raw = col(7)

    matches = parse_matches_block(matches_raw, date_str)
    if not matches:
        matches = [
            {
                "lig": short_title or "Günün Özeti",
                "tarih": date_str,
                "ev": summary_text or "Maç Özeti",
                "deplasman": "",
                "skor": "",
            }
        ]

    if not narration:
        parts = [f"{date_str} tarihli futbol maç özeti."]
        if short_title:
            parts.append(short_title)
        for m in matches[:8]:
            if m["skor"]:
                parts.append(f"{m['lig']}: {m['ev']} {m['skor']} {m['deplasman']}".strip())
            else:
                parts.append(m["ev"])
        narration = " ".join(parts)

    title = short_title or f"Günlük Maç Özeti ({date_str}) | {len(matches)} Maç"
    log(f"Sheets satırı seçildi: {pkg_id} ({date_str}), maç sayısı: {len(matches)}")

    return {
        "package_id": pkg_id,
        "date": date_str,
        "title": title,
        "narration": narration,
        "matches": matches,
    }


def render_frame(
    image_path: Path,
    title: str,
    date_str: str,
    matches: list[dict[str, str]],
    narration: str,
    width: int,
    height: int,
) -> None:
    img = Image.new("RGB", (width, height), color=(12, 19, 30))
    draw = ImageDraw.Draw(img)

    font_header = find_font(54, bold=True)
    font_sub = find_font(28, bold=False)
    font_league = find_font(30, bold=True)
    font_match = find_font(34, bold=True)
    font_caption = find_font(32, bold=False)

    # Üst şerit
    header_h = 140
    draw.rectangle([0, 0, width, header_h], fill=(20, 83, 45))
    draw.text((64, 26), "GÜNLÜK FUTBOL MAÇ ÖZETİ", font=font_header, fill=(255, 255, 255))
    draw.text((64, 92), f"{date_str}  •  {title[:95]}", font=font_sub, fill=(220, 252, 231))

    # Alt spiker/altyazı bandı
    caption_h = 230
    caption_top = height - caption_h
    draw.rectangle([0, caption_top, width, height], fill=(15, 23, 42))
    draw.line([(0, caption_top), (width, caption_top)], fill=(56, 189, 248), width=4)
    draw.text((64, caption_top + 18), "SPİKER METNİ", font=font_league, fill=(125, 211, 252))

    wrapped_narration = textwrap.wrap(narration, width=105)[:4]
    cy = caption_top + 58
    for line in wrapped_narration:
        draw.text((64, cy), line, font=font_caption, fill=(241, 245, 249))
        cy += 40

    # Orta alan: maç kartları (2 sütun grid)
    area_top = header_h + 36
    area_bottom = caption_top - 32
    cols = 2 if width >= height else 1
    margin_x = 64
    gap_x = 32
    gap_y = 24
    col_w = (width - margin_x * 2 - gap_x * (cols - 1)) // cols

    visible_matches = matches[:10]
    rows_count = max(1, (len(visible_matches) + cols - 1) // cols)
    card_h = max(110, min(175, (area_bottom - area_top - gap_y * (rows_count - 1)) // rows_count))

    for idx, m in enumerate(visible_matches):
        r = idx // cols
        c = idx % cols
        x0 = margin_x + c * (col_w + gap_x)
        y0 = area_top + r * (card_h + gap_y)
        if y0 + card_h > area_bottom:
            break
        x1 = x0 + col_w
        y1 = y0 + card_h

        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=18,
            fill=(24, 35, 51),
            outline=(56, 189, 248),
            width=2,
        )
        draw.text((x0 + 24, y0 + 16), m["lig"][:36], font=font_league, fill=(125, 211, 252))
        if m["skor"]:
            match_line = f"{m['ev']}  {m['skor']}  {m['deplasman']}".strip()
        else:
            match_line = m["ev"]
        draw.text((x0 + 24, y0 + 62), match_line[:58], font=font_match, fill=(255, 255, 255))

    img.save(image_path)


def synthesize_audio(text: str, out_mp3: Path, work_dir: Path) -> str:
    """gTTS -> espeak-ng -> sessiz MP3 yedek zinciri."""
    if gTTS is not None:
        try:
            log("Seslendirme: gTTS deneniyor...")
            tts = gTTS(text=text, lang=LANG, slow=False)
            tts.save(str(out_mp3))
            if out_mp3.exists() and out_mp3.stat().st_size > 0:
                return "gtts"
        except Exception as exc:
            log(f"gTTS başarısız ({exc}); espeak-ng yedeğine geçiliyor.")
    else:
        log("gTTS yüklü değil; espeak-ng yedeğine geçiliyor.")

    if shutil.which("espeak-ng"):
        try:
            wav_path = work_dir / "narration.wav"
            subprocess.run(
                ["espeak-ng", "-v", LANG, "-w", str(wav_path), text],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(wav_path),
                    "-ar",
                    "44100",
                    "-ac",
                    "1",
                    "-codec:a",
                    "libmp3lame",
                    "-q:a",
                    "4",
                    str(out_mp3),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            if out_mp3.exists() and out_mp3.stat().st_size > 0:
                return "espeak-ng"
        except Exception as exc:
            log(f"espeak-ng başarısız ({exc}); sessiz ses kanalına geçiliyor.")

    log("Ses motoru bulunamadı; 12 saniyelik sessiz MP3 üretiliyor.")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            "12",
            "-q:a",
            "9",
            str(out_mp3),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return "silent"


def render_video(frame_path: Path, audio_path: Path, out_mp4: Path) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-loop",
        "1",
        "-framerate",
        str(FPS),
        "-i",
        str(frame_path),
        "-i",
        str(audio_path),
        "-c:v",
        "libx264",
        "-tune",
        "stillimage",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "1",
        "-b:a",
        "128k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)


def main() -> int:
    width = int(os.getenv("VIDEO_WIDTH", str(DEFAULT_WIDTH)))
    height = int(os.getenv("VIDEO_HEIGHT", str(DEFAULT_HEIGHT)))
    log(f"Hedef çözünürlük: {width}x{height}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = load_package_from_sheets()

    title = payload["title"]
    date_str = payload["date"]
    narration = payload["narration"]
    matches = payload["matches"]

    with tempfile.TemporaryDirectory(prefix="futbol_video_") as tmp:
        tmp_dir = Path(tmp)
        frame_path = tmp_dir / "frame.png"
        audio_path = tmp_dir / "narration.mp3"

        render_frame(frame_path, title, date_str, matches, narration, width, height)
        tts_engine = synthesize_audio(narration, audio_path, tmp_dir)
        render_video(frame_path, audio_path, OUTPUT_VIDEO)

    meta = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "package_id": payload["package_id"],
        "date": date_str,
        "title": title,
        "narration": narration,
        "tts_engine": tts_engine,
        "resolution": f"{width}x{height}",
        "match_count": len(matches),
        "video_path": str(OUTPUT_VIDEO.relative_to(BASE_DIR)),
    }
    OUTPUT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"Tamamlandı: {OUTPUT_VIDEO} (ses: {tts_engine}, çözünürlük: {width}x{height})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
