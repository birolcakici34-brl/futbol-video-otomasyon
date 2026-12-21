#!/usr/bin/env python3
"""Günlük futbol maç özeti videosu ve meta verisi üretici.

Özellikler:
- Google Sheets'ten güvenli okuma (boş başlık / yinelenen sütun hatası olmadan)
- Pillow ile 1080x1920 (veya isteğe bağlı yatay) özet kareleri üretimi
- Seslendirme: gTTS (from gtts import gTTS) -> espeak-ng -> sessiz MP3 yedek zinciri
- FFmpeg ile video birleştirme ve output/gunluk_ozet.mp4 + output/meta.json üretimi
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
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

WIDTH = int(os.getenv("VIDEO_WIDTH", "1080"))
HEIGHT = int(os.getenv("VIDEO_HEIGHT", "1920"))
FPS = int(os.getenv("VIDEO_FPS", "30"))
LANG = os.getenv("TTS_LANG", "tr")


def log(msg: str) -> None:
    print(f"[video_uret] {msg}", flush=True)


def find_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def load_service_account_info() -> dict[str, Any] | None:
    raw = os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        return json.loads(raw)
    candidate = Path(raw)
    if candidate.exists():
        return json.loads(candidate.read_text(encoding="utf-8"))
    return None


def safe_records_from_worksheet(sheet: Any) -> list[dict[str, str]]:
    """get_all_records() yerine get_all_values() kullanarak boş başlık hatalarını önler."""
    values = sheet.get_all_values()
    if not values or len(values) < 2:
        return []

    raw_headers = [str(h).strip() for h in values[0]]
    seen: dict[str, int] = {}
    headers: list[str] = []
    for idx, h in enumerate(raw_headers):
        if not h:
            headers.append(f"__empty_{idx}")
            continue
        count = seen.get(h, 0) + 1
        seen[h] = count
        headers.append(h if count == 1 else f"{h}_{count}")

    records: list[dict[str, str]] = []
    for row in values[1:]:
        if not any(str(cell).strip() for cell in row):
            continue
        item: dict[str, str] = {}
        for i, key in enumerate(headers):
            if key.startswith("__empty_"):
                continue
            val = str(row[i]).strip() if i < len(row) else ""
            item[key] = val
        if any(item.values()):
            records.append(item)
    return records


def load_matches_from_sheets() -> list[dict[str, str]]:
    sheet_id = os.getenv("SHEET_ID", "").strip()
    sa_info = load_service_account_info()

    if not sheet_id or not sa_info or gspread is None or Credentials is None:
        log("Sheets bilgisi eksik veya kütüphane yok; örnek maç verisi kullanılıyor.")
        return fallback_matches()

    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    creds = Credentials.from_service_account_info(sa_info, scopes=scopes)
    client = gspread.authorize(creds)

    spreadsheet = client.open_by_key(sheet_id)
    worksheet_name = os.getenv("SHEET_WORKSHEET", "").strip()
    sheet = spreadsheet.worksheet(worksheet_name) if worksheet_name else spreadsheet.sheet1

    records = safe_records_from_worksheet(sheet)
    if not records:
        log("Sayfada kayıt bulunamadı; örnek maç verisi kullanılıyor.")
        return fallback_matches()

    normalized: list[dict[str, str]] = []
    for rec in records:
        lower_map = {k.lower().strip(): v for k, v in rec.items()}
        home = (
            lower_map.get("ev_sahibi")
            or lower_map.get("ev")
            or lower_map.get("home")
            or lower_map.get("takim1")
            or ""
        )
        away = (
            lower_map.get("deplasman")
            or lower_map.get("away")
            or lower_map.get("takim2")
            or ""
        )
        score = (
            lower_map.get("skor")
            or lower_map.get("score")
            or lower_map.get("sonuc")
            or ""
        )
        league = (
            lower_map.get("lig")
            or lower_map.get("league")
            or lower_map.get("turnuva")
            or "Günün Maçı"
        )
        date_str = (
            lower_map.get("tarih")
            or lower_map.get("date")
            or dt.date.today().isoformat()
        )
        if home or away or score:
            normalized.append(
                {
                    "lig": league,
                    "tarih": date_str,
                    "ev": home or "Takım A",
                    "deplasman": away or "Takım B",
                    "skor": score or "-",
                }
            )

    return normalized if normalized else fallback_matches()


def fallback_matches() -> list[dict[str, str]]:
    today = dt.date.today().isoformat()
    return [
        {
            "lig": "Günün Özeti",
            "tarih": today,
            "ev": "Ev Sahibi",
            "deplasman": "Deplasman",
            "skor": "0 - 0",
        }
    ]


def build_narration_and_title(matches: list[dict[str, str]]) -> tuple[str, str]:
    today = dt.date.today().strftime("%d.%m.%Y")
    top_matches = matches[:5]
    title = f"Günlük Maç Özeti ({today}) | {len(top_matches)} Maç"

    lines = [f"{today} tarihli günlük futbol maç özeti."]
    for idx, m in enumerate(top_matches, start=1):
        lines.append(
            f"{idx}. {m['lig']}: {m['ev']} {m['skor']} {m['deplasman']}."
        )
    lines.append("Detaylar ve yarının programı için takipte kalın.")
    return title, " ".join(lines)


def render_frame(image_path: Path, title: str, matches: list[dict[str, str]]) -> None:
    img = Image.new("RGB", (WIDTH, HEIGHT), color=(14, 22, 33))
    draw = ImageDraw.Draw(img)

    font_header = find_font(56)
    font_sub = find_font(34)
    font_match = find_font(42)
    font_meta = find_font(28)

    # Üst şerit
    draw.rectangle([0, 0, WIDTH, 190], fill=(22, 101, 52))
    draw.text((60, 58), "GÜNLÜK MAÇ ÖZETİ", font=font_header, fill=(255, 255, 255))
    draw.text((60, 130), title[:72], font=font_meta, fill=(220, 252, 231))

    # Maç kartları
    y = 260
    card_h = 220
    gap = 36
    for m in matches[:5]:
        if y + card_h > HEIGHT - 160:
            break
        draw.rounded_rectangle(
            [60, y, WIDTH - 60, y + card_h],
            radius=24,
            fill=(26, 38, 54),
            outline=(56, 189, 248),
            width=3,
        )
        draw.text((95, y + 24), m["lig"][:40], font=font_meta, fill=(125, 211, 252))
        line = f"{m['ev']}   {m['skor']}   {m['deplasman']}"
        draw.text((95, y + 86), line[:44], font=font_match, fill=(255, 255, 255))
        draw.text((95, y + 158), f"Tarih: {m['tarih']}", font=font_sub, fill=(148, 163, 184))
        y += card_h + gap

    # Alt bilgi
    draw.rectangle([0, HEIGHT - 110, WIDTH, HEIGHT], fill=(15, 23, 42))
    draw.text(
        (60, HEIGHT - 74),
        "Otomatik Özet Yayını • Futbol Video Otomasyon",
        font=font_meta,
        fill=(203, 213, 225),
    )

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
            cmd = ["espeak-ng", "-v", LANG, "-w", str(wav_path), text]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(wav_path),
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
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)


def main() -> int:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    matches = load_matches_from_sheets()
    title, narration = build_narration_and_title(matches)

    with tempfile.TemporaryDirectory(prefix="futbol_video_") as tmp:
        tmp_dir = Path(tmp)
        frame_path = tmp_dir / "frame.png"
        audio_path = tmp_dir / "narration.mp3"

        render_frame(frame_path, title, matches)
        tts_engine = synthesize_audio(narration, audio_path, tmp_dir)
        render_video(frame_path, audio_path, OUTPUT_VIDEO)

    meta = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "title": title,
        "narration": narration,
        "tts_engine": tts_engine,
        "match_count": len(matches),
        "video_path": str(OUTPUT_VIDEO.relative_to(BASE_DIR)),
    }
    OUTPUT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    log(f"Tamamlandı: {OUTPUT_VIDEO} (ses: {tts_engine})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
