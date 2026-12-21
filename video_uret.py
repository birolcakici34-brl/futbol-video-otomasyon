import datetime
import json
import os
import subprocess
import tempfile
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials
from gtts import gTTS
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = BASE_DIR / "output"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

VIDEO_OUT = OUTPUT_DIR / "gunluk_ozet.mp4"
META_OUT = OUTPUT_DIR / "meta.json"

WIDTH, HEIGHT = 1080, 1920
FPS = 30


def find_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if os.path.exists(path):
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def load_matches_from_sheets() -> list[dict[str, str]]:
    sheet_id = os.environ.get("SHEET_ID", "").strip()
    sa_json = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()

    if not sheet_id or not sa_json:
        return [
            {
                "lig": "Süper Lig",
                "ev": "Galatasaray",
                "skor": "2 - 1",
                "deplasman": "Fenerbahçe",
                "ozet": "İkinci yarıda gelen gollerle maç tamamlandı.",
            }
        ]

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tmp:
        tmp.write(sa_json)
        creds_path = tmp.name

    try:
        scopes = ["https://www.googleapis.com/auth/spreadsheets.readonly"]
        creds = Credentials.from_service_account_file(creds_path, scopes=scopes)
        client = gspread.authorize(creds)
        sheet = client.open_by_key(sheet_id).sheet1
        records = sheet.get_all_records()
    finally:
        if os.path.exists(creds_path):
            os.remove(creds_path)

    today_str = datetime.date.today().isoformat()
    matches: list[dict[str, str]] = []
    for row in records:
        tarih = str(row.get("tarih", "")).strip()
        if tarih and tarih != today_str:
            continue
        ev = str(row.get("ev", "")).strip()
        deplasman = str(row.get("deplasman", "")).strip()
        if not ev or not deplasman:
            continue
        matches.append(
            {
                "lig": str(row.get("lig", "Futbol")).strip() or "Futbol",
                "ev": ev,
                "skor": str(row.get("skor", "0 - 0")).strip() or "0 - 0",
                "deplasman": deplasman,
                "ozet": str(row.get("ozet", "")).strip(),
            }
        )

    if not matches and records:
        for row in records[-5:]:
            ev = str(row.get("ev", "")).strip()
            deplasman = str(row.get("deplasman", "")).strip()
            if ev and deplasman:
                matches.append(
                    {
                        "lig": str(row.get("lig", "Futbol")).strip() or "Futbol",
                        "ev": ev,
                        "skor": str(row.get("skor", "0 - 0")).strip() or "0 - 0",
                        "deplasman": deplasman,
                        "ozet": str(row.get("ozet", "")).strip(),
                    }
                )

    return matches or [
        {
            "lig": "Günün Özeti",
            "ev": "Ev Sahibi",
            "skor": "0 - 0",
            "deplasman": "Deplasman",
            "ozet": "Bugün için kayıtlı maç verisi bulunamadı.",
        }
    ]


def build_frame(matches: list[dict[str, str]], frame_path: Path) -> None:
    img = Image.new("RGB", (WIDTH, HEIGHT), (12, 20, 38))
    draw = ImageDraw.Draw(img)

    title_font = find_font(64)
    date_font = find_font(38)
    match_font = find_font(46)
    sub_font = find_font(32)

    today_str = datetime.date.today().strftime("%d.%m.%Y")
    draw.rectangle([0, 0, WIDTH, 260], fill=(22, 101, 52))
    draw.text((70, 72), "GÜNÜN MAÇ ÖZETLERİ", font=title_font, fill=(255, 255, 255))
    draw.text((70, 165), f"Tarih: {today_str}", font=date_font, fill=(220, 252, 231))

    y = 330
    for idx, m in enumerate(matches[:6], start=1):
        card_top = y
        card_bottom = y + 215
        draw.rounded_rectangle(
            [60, card_top, WIDTH - 60, card_bottom],
            radius=28,
            fill=(23, 37, 66),
            outline=(59, 130, 246),
            width=3,
        )
        draw.text((95, card_top + 22), f"{idx}. {m['lig']}", font=sub_font, fill=(147, 197, 253))
        line = f"{m['ev']}  {m['skor']}  {m['deplasman']}"
        draw.text((95, card_top + 78), line[:44], font=match_font, fill=(255, 255, 255))
        if m["ozet"]:
            draw.text((95, card_top + 148), m["ozet"][:58], font=sub_font, fill=(203, 213, 225))
        y = card_bottom + 32

    img.save(frame_path)


def build_narration(matches: list[dict[str, str]]) -> str:
    today_str = datetime.date.today().strftime("%d %B %Y")
    parts = [f"{today_str} günün maç özetleri."]
    for m in matches[:6]:
        sentence = f"{m['lig']}: {m['ev']} {m['skor']} {m['deplasman']}."
        if m["ozet"]:
            sentence += f" {m['ozet']}"
        parts.append(sentence)
    return " ".join(parts)


def synthesize_audio(text: str, audio_path: Path) -> None:
    try:
        tts = gTTS(text=text, lang="tr")
        tts.save(str(audio_path))
        if audio_path.exists() and audio_path.stat().st_size > 0:
            return
    except Exception as exc:
        print(f"gTTS basarisiz, espeak-ng yedegine geciliyor: {exc}")

    wav_path = audio_path.with_suffix(".wav")
    subprocess.run(
        ["espeak-ng", "-v", "tr", "-w", str(wav_path), text],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-i", str(wav_path), "-c:a", "aac", "-b:a", "128k", str(audio_path)],
        check=True,
    )


def render_video(frame_path: Path, audio_path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loop",
            "1",
            "-i",
            str(frame_path),
            "-i",
            str(audio_path),
            "-c:v",
            "libx264",
            "-t",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(FPS),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-shortest",
            str(VIDEO_OUT),
        ],
        check=True,
    )


def write_meta(matches: list[dict[str, str]]) -> None:
    today_str = datetime.date.today().strftime("%d.%m.%Y")
    leagues = sorted({m["lig"] for m in matches if m.get("lig")})
    title = f"Günün Maç Özetleri ({today_str})"[:100]
    description = (
        f"{today_str} tarihli maç sonuçları ve özetleri.\n\n"
        + "\n".join(f"- [{m['lig']}] {m['ev']} {m['skor']} {m['deplasman']}" for m in matches[:10])
    )
    meta = {
        "title": title,
        "description": description,
        "tags": ["futbol", "maç özeti", "skorlar", *leagues[:5]],
    }
    META_OUT.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    matches = load_matches_from_sheets()
    frame_path = OUTPUT_DIR / "frame.png"
    audio_path = OUTPUT_DIR / "narration.mp3"

    build_frame(matches, frame_path)
    narration = build_narration(matches)
    synthesize_audio(narration, audio_path)
    render_video(frame_path, audio_path)
    write_meta(matches)

    print(f"Video uretildi: {VIDEO_OUT}")
    print(f"Meta uretildi: {META_OUT}")


if __name__ == "__main__":
    main()
