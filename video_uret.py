import json
import os
import subprocess
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials
from PIL import Image, ImageDraw, ImageFont

IN_DIR = Path("assets/gorseller")
WORK_DIR = Path("work/skorlu")
OUT_FILE = Path("output/gunluk_ozet.mp4")

WORK_DIR.mkdir(parents=True, exist_ok=True)
OUT_FILE.parent.mkdir(parents=True, exist_ok=True)


def sheets_metinlerini_al(
    sheet_id: str | None = None,
    sheet_name: str = "futbol_otomasyon",
    worksheet_name: str = "Videolar",
    sa_json_env: str = "GDRIVE_SERVICE_ACCOUNT_JSON",
) -> tuple[str, str]:
    env_skor = os.environ.get("SKOR_METNI", "").strip()
    env_spiker = os.environ.get("SPIKER_METNI", "").strip()
    if env_skor and env_spiker:
        return env_skor, env_spiker

    sa_raw = os.environ.get(sa_json_env, "").strip()
    if not sa_raw:
        raise ValueError(f"{sa_json_env} ortam değişkeni boş veya tanımlı değil.")

    sa_info = json.loads(sa_raw)
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    creds = Credentials.from_service_account_info(sa_info, scopes=scopes)
    client = gspread.authorize(creds)

    target_id = (sheet_id or os.environ.get("SHEET_ID", "")).strip()
    spreadsheet = client.open_by_key(target_id) if target_id else client.open(sheet_name)
    ws = spreadsheet.worksheet(worksheet_name)

    rows = ws.get_all_values()
    if not rows:
        raise RuntimeError(f"'{worksheet_name}' sayfasında veri bulunamadı.")

    secili_satir = None
    for row in reversed(rows):
        durum = row[2].strip() if len(row) > 2 else ""
        if durum == "ICERIK_HAZIR":
            secili_satir = row
            break

    if secili_satir is None:
        secili_satir = rows[-1]

    spiker_metni = secili_satir[6].strip() if len(secili_satir) > 6 else ""
    skor_metni = secili_satir[7].strip() if len(secili_satir) > 7 else ""

    if not skor_metni or not spiker_metni:
        raise RuntimeError("Seçilen satırda skor_metni (H) veya spiker_metni (G) boş.")

    return skor_metni, spiker_metni


def main() -> None:
    skor_metni, spiker_metni = sheets_metinlerini_al()

    images = sorted(
        [
            p
            for p in IN_DIR.iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}
        ]
    )
    if not images:
        raise RuntimeError(f"'{IN_DIR}' içinde işlenecek görsel bulunamadı.")

    font = ImageFont.load_default()
    satir_ozeti = " | ".join(line.strip() for line in skor_metni.splitlines() if line.strip())

    for idx, img_path in enumerate(images, start=1):
        im = Image.open(img_path).convert("RGB")
        draw = ImageDraw.Draw(im)
        w, h = im.size
        bar_h = max(80, int(h * 0.14))
        draw.rectangle([0, h - bar_h, w, h], fill=(15, 23, 42))
        draw.text((24, h - bar_h + 20), satir_ozeti[:240], fill=(255, 255, 255), font=font)
        im.save(WORK_DIR / f"frame_{idx:03d}.png")

    frame_video = WORK_DIR / "klib.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-framerate",
            "1/4",
            "-i",
            str(WORK_DIR / "frame_%03d.png"),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(frame_video),
        ],
        check=True,
    )

    ses_dosyasi = Path("work/spiker.mp3")
    if spiker_metni and ses_dosyasi.exists():
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(frame_video),
                "-i",
                str(ses_dosyasi),
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-shortest",
                str(OUT_FILE),
            ],
            check=True,
        )
    else:
        OUT_FILE.write_bytes(frame_video.read_bytes())

    print("Video hazır:", OUT_FILE)
    print("Spiker metni uzunluğu:", len(spiker_metni))


if __name__ == "__main__":
    main()
