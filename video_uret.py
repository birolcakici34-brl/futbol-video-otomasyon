import glob
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Optional, Tuple

import gspread
from google.oauth2.service_account import Credentials
from PIL import Image, ImageDraw, ImageFont

for _pattern in (
    "/opt/hostedtoolcache/Python/*/x64/lib/python3.*/site-packages",
    "/home/runner/.local/lib/python3.*/site-packages",
    "/usr/local/lib/python3.*/dist-packages",
    "/usr/lib/python3/dist-packages",
):
    for _site in sorted(glob.glob(_pattern), reverse=True):
        if Path(_site).is_dir() and _site not in sys.path:
            sys.path.insert(0, _site)

try:
    from gTTS import gTTS  # type: ignore

    GTTS_AVAILABLE = True
    GTTS_IMPORT_ERROR = ""
except Exception as exc:
    gTTS = None  # type: ignore
    GTTS_AVAILABLE = False
    GTTS_IMPORT_ERROR = str(exc)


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


def _sessiz_ses_uret(ses_dosyasi: Path, sure_sn: int = 12) -> Optional[Path]:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=mono",
        "-t",
        str(sure_sn),
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(ses_dosyasi),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
        return ses_dosyasi
    return None


def ses_dosyasi_uret(spiker_metni: str, ses_dosyasi: Path, kare_sayisi: int, kare_suresi_sn: int) -> Optional[Path]:
    ses_dosyasi.parent.mkdir(parents=True, exist_ok=True)
    metin = " ".join(spiker_metni.split()).strip()
    toplam_sure = max(6, kare_sayisi * kare_suresi_sn)

    if not metin:
        print("Uyari: Spiker metni bos, sessiz yedek sese geciliyor.")
        return _sessiz_ses_uret(ses_dosyasi, sure_sn=toplam_sure)

    if GTTS_AVAILABLE:
        try:
            tts = gTTS(text=metin, lang="tr", slow=False)
            tts.save(str(ses_dosyasi))
            if ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
                return ses_dosyasi
        except Exception as exc:
            print(f"Uyari: gTTS ses uretimi basarisiz ({exc}), sessiz yedek sese geciliyor.")
    else:
        print(f"Uyari: gTTS kullanilamiyor ({GTTS_IMPORT_ERROR}), sessiz yedek sese geciliyor.")

    return _sessiz_ses_uret(ses_dosyasi, sure_sn=toplam_sure)


def _font_yukle(boyut: int):
    font_adaylari = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]
    for f in font_adaylari:
        if Path(f).exists():
            return ImageFont.truetype(f, boyut)
    return ImageFont.load_default()


def _metni_sigdir(draw: ImageDraw.ImageDraw, metin: str, font, max_genislik: int) -> list[str]:
    temiz = " ".join(metin.split())
    if not temiz:
        return []
    satirlar: list[str] = []
    for genislik_karakter in range(95, 25, -5):
        aday_satirlar = textwrap.wrap(temiz, width=genislik_karakter)
        if not aday_satirlar:
            continue
        en_uzun = max(
            (draw.textbbox((0, 0), s, font=font)[2] - draw.textbbox((0, 0), s, font=font)[0])
            for s in aday_satirlar
        )
        satirlar = aday_satirlar
        if en_uzun <= max_genislik:
            break
    return satirlar[:3]


def gorsellere_metin_ekle(
    gorsel_yollari: list[Path],
    out_dir: Path,
    skor_metni: str,
    spiker_metni: str,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    islenecekler: list[Path] = []

    font_ust = _font_yukle(34)
    font_alt = _font_yukle(28)

    for idx, img_path in enumerate(gorsel_yollari, start=1):
        with Image.open(img_path) as im:
            frame = im.convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)

        draw = ImageDraw.Draw(frame, "RGBA")

        if skor_metni:
            skor_satirlar = _metni_sigdir(draw, skor_metni, font_ust, max_genislik=1740)
            satir_yukseklik = 42
            kutu_yukseklik = max(90, len(skor_satirlar) * satir_yukseklik + 36)
            draw.rectangle([40, 35, 1880, 35 + kutu_yukseklik], fill=(10, 20, 35, 205))
            y_pos = 53
            for satir in skor_satirlar:
                draw.text((70, y_pos), satir, font=font_ust, fill=(255, 255, 255, 255))
                y_pos += satir_yukseklik

        if spiker_metni:
            alt_satirlar = _metni_sigdir(draw, spiker_metni, font_alt, max_genislik=1740)
            alt_satir_yukseklik = 36
            kutu_yukseklik = max(86, len(alt_satirlar) * alt_satir_yukseklik + 32)
            ust_y = 1040 - kutu_yukseklik
            draw.rectangle([40, ust_y, 1880, 1040], fill=(10, 20, 35, 215))
            y_pos = ust_y + 16
            for satir in alt_satirlar:
                draw.text((70, y_pos), satir, font=font_alt, fill=(240, 248, 255, 255))
                y_pos += alt_satir_yukseklik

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
        cmd.extend(["-i", str(ses_dosyasi), "-c:a", "aac", "-b:a", "192k", "-shortest"])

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
    print(f"gTTS kullanilabilir mi: {GTTS_AVAILABLE}")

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

    kare_suresi_sn = 4
    aktif_ses = ses_dosyasi_uret(spiker_metni, ses_dosyasi, len(gorseller), kare_suresi_sn)
    if aktif_ses:
        print(f"Ses dosyasi olusturuldu: {aktif_ses} ({aktif_ses.stat().st_size} bayt)")
    else:
        print("Uyari: Ses dosyasi olusturulamadi; sessiz video olusturulacak.")

    print(f"Islenecek gorsel sayisi: {len(gorseller)}")
    gorsellere_metin_ekle(gorseller, skorlu_dir, skor_metni, spiker_metni)
    print("Kareler olusturuldu, FFmpeg baslatiliyor...")
    video_birlestir(skorlu_dir, aktif_ses, cikti_dosyasi, kare_suresi_sn=kare_suresi_sn)

    if not cikti_dosyasi.exists() or cikti_dosyasi.stat().st_size == 0:
        raise RuntimeError(f"Video dosyasi olusturulamadi: {cikti_dosyasi}")

    print(f"Video hazir: {cikti_dosyasi} ({cikti_dosyasi.stat().st_size} bayt)")


if __name__ == "__main__":
    main()
