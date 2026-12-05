import json
import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple

import gspread
from google.oauth2.service_account import Credentials
from PIL import Image, ImageDraw, ImageFont


SHEET_NAME = "futbol_otomasyon"
WORKSHEET_NAME = "Videolar"
SA_ENV_VAR = "GDRIVE_SERVICE_ACCOUNT_JSON"


def sheets_metinlerini_al(
    sheet_name: str = SHEET_NAME,
    worksheet_name: str = WORKSHEET_NAME,
    sa_json_env: str = SA_ENV_VAR,
) -> Tuple[str, str]:
    sa_json_str = os.environ.get(sa_json_env, "").strip()
    if not sa_json_str:
        raise ValueError(f"{sa_json_env} ortam degiskeni bos veya tanimli degil.")

    info = json.loads(sa_json_str)
    scopes = [
        "https://www.googleapis.com/auth/spreadsheets.readonly",
        "https://www.googleapis.com/auth/drive.readonly",
    ]
    creds = Credentials.from_service_account_info(info, scopes=scopes)
    client = gspread.authorize(creds)

    sheet_id = os.environ.get("SHEET_ID", "").strip()
    spreadsheet = client.open_by_key(sheet_id) if sheet_id else client.open(sheet_name)
    ws = spreadsheet.worksheet(worksheet_name)

    rows = ws.get_all_values()
    if not rows:
        raise RuntimeError(f"'{worksheet_name}' sayfasinda veri bulunamadi.")

    secilen_satir = None
    for row in rows[1:]:
        durum = row[2].strip().lower() if len(row) > 2 else ""
        if durum in ("hazir", "bekliyor", "aktif", ""):
            secilen_satir = row
            break

    if secilen_satir is None:
        secilen_satir = rows[-1]

    spiker_metni = secilen_satir[6].strip() if len(secilen_satir) > 6 else ""
    skor_metni = secilen_satir[7].strip() if len(secilen_satir) > 7 else ""

    if not skor_metni and not spiker_metni:
        raise RuntimeError("Secilen satirda hem skor metni (H) hem spiker metni (G) bos.")

    return skor_metni, spiker_metni


def _font_yukle(boyut: int):
    font_adaylari = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for f in font_adaylari:
        if Path(f).exists():
            return ImageFont.truetype(f, boyut)
    return ImageFont.load_default()


def gorsellere_metin_ekle(
    gorsel_yollari: list[Path],
    out_dir: Path,
    skor_metni: str,
    spiker_metni: str,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    islenecekler: list[Path] = []

    font_ust = _font_yukle(44)
    font_alt = _font_yukle(30)

    for idx, img_path in enumerate(gorsel_yollari, start=1):
        with Image.open(img_path) as im:
            frame = im.convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)

        draw = ImageDraw.Draw(frame, "RGBA")

        if skor_metni:
            draw.rectangle([40, 35, 1880, 125], fill=(10, 20, 35, 200))
            draw.text((70, 55), skor_metni[:110], font=font_ust, fill=(255, 255, 255, 255))

        if spiker_metni:
            draw.rectangle([40, 915, 1880, 1035], fill=(10, 20, 35, 210))
            draw.text((70, 945), spiker_metni[:140], font=font_alt, fill=(240, 248, 255, 255))

        hedef = out_dir / f"frame_{idx:03d}.png"
        frame.save(hedef, "PNG")
        islenecekler.append(hedef)

    return islenecekler


def video_birlestir(
    kare_klasoru: Path,
    ses_dosyasi: Optional[Path],
    cikti_dosyasi: Path,
    kare_suresi_sn: int = 4,
) -> None:
    cikti_dosyasi.parent.mkdir(parents=True, exist_ok=True)
    fps = 1 / kare_suresi_sn

    cmd = [
        "ffmpeg",
        "-y",
        "-framerate",
        str(fps),
        "-i",
        str(kare_klasoru / "frame_%03d.png"),
    ]

    if ses_dosyasi and ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
        cmd.extend(["-i", str(ses_dosyasi), "-shortest"])

    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-r",
            "30",
            str(cikti_dosyasi),
        ]
    )

    subprocess.run(cmd, check=True)


def main() -> None:
    kok_dizin = Path.cwd()
    images_dir = kok_dizin / "assets" / "gorseller"
    work_dir = kok_dizin / "work"
    skorlu_dir = work_dir / "skorlu"
    ses_dosyasi = work_dir / "spiker.mp3"
    cikti_dosyasi = kok_dizin / "output" / "gunluk_ozet.mp4"

    images_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    cikti_dosyasi.parent.mkdir(parents=True, exist_ok=True)

    print(f"Calisma dizini: {kok_dizin}")
    print(f"Gorsel klasoru: {images_dir}")

    skor_metni, spiker_metni = sheets_metinlerini_al()
    print("Sheets verileri alindi.")

    desteklenen = {".jpg", ".jpeg", ".png", ".webp"}
    gorseller = sorted(
        [p for p in images_dir.iterdir() if p.is_file() and p.suffix.lower() in desteklenen]
    )

    if not gorseller:
        raise FileNotFoundError(
            f"'{images_dir}' klasorunde (.jpg, .jpeg, .png, .webp) gorsel bulunamadi."
        )

    print(f"Islenecek gorsel sayisi: {len(gorseller)}")
    gorsellere_metin_ekle(gorseller, skorlu_dir, skor_metni, spiker_metni)
    print("Kareler olusturuldu, FFmpeg baslatiliyor...")
    video_birlestir(skorlu_dir, ses_dosyasi, cikti_dosyasi)

    if not cikti_dosyasi.exists() or cikti_dosyasi.stat().st_size == 0:
        raise RuntimeError(f"Video dosyasi olusturulamadi: {cikti_dosyasi}")

    print(f"Video hazir: {cikti_dosyasi} ({cikti_dosyasi.stat().st_size} bayt)")


if __name__ == "__main__":
    main()
