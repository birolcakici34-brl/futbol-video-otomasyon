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
SPICY_DEFAULT_SA_ENV = "GDRIVE_SERVICE_ACCOUNT_JSON"


def _resolve_base_dir() -> Path:
    cwd = Path.cwd()
    if (cwd / "assets").exists() or (cwd / "work").exists() or (cwd / "output").exists():
        return cwd
    script_dir = Path(__file__).resolve().parent
    return script_dir


def _resolve_images_dir(base_dir: Path) -> Path:
    candidates = [
        base_dir / "assets" / "gorseller",
        Path("assets/gorseller"),
        Path(__file__).resolve().parent / "assets" / "gorseller",
    ]
    for path in candidates:
        if path.exists() and any(path.iterdir()):
            return path
    target = base_dir / "assets" / "gorseller"
    target.mkdir(parents=True, exist_ok=True)
    return target


def sheets_metinlerini_al(
    sheet_name: str = SHEET_NAME,
    worksheet_name: str = WORKSHEET_NAME,
    sa_json_env: str = SPICY_DEFAULT_SA_ENV,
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

    # C = Durum (index 2), G = Spiker metni (index 6), H = Mac sonuclari (index 7)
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
