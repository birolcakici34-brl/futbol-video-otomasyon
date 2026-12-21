import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials
from gTTS import gTTS
from PIL import Image, ImageDraw, ImageFont

KOK_DIZIN = Path(__file__).resolve().parent
CIKTI_KLASORU = KOK_DIZIN / "output"
CIKTI_DOSYASI = CIKTI_KLASORU / "gunluk_ozet.mp4"
META_DOSYASI = CIKTI_KLASORU / "meta.json"

GENISLIK = 1920
YUKSEKLIK = 1080
FPS = 30

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]

FONT_ADAYLARI = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/arial.ttf",
]


def font_bul(boyut: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for yol in FONT_ADAYLARI:
        if os.path.exists(yol):
            return ImageFont.truetype(yol, boyut)
    return ImageFont.load_default()


def sheet_baglan() -> gspread.Spreadsheet:
    raw_json = os.getenv("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()
    sheet_id = os.getenv("SHEET_ID", "").strip()
    if not raw_json:
        raise ValueError("GDRIVE_SERVICE_ACCOUNT_JSON ortam degiskeni bos.")
    if not sheet_id:
        raise ValueError("SHEET_ID ortam degiskeni bos.")

    creds_dict = json.loads(raw_json)
    creds = Credentials.from_service_account_info(creds_dict, scopes=SCOPES)
    client = gspread.authorize(creds)
    return client.open_by_key(sheet_id)


def meta_bilgilerini_al(
    spreadsheet: gspread.Spreadsheet, satirlar: list[list[str]]
) -> tuple[str, str]:
    tarih_str = datetime.now().strftime("%d.%m.%Y")
    varsayilan_baslik = f"Gunluk Futbol Ozeti - {tarih_str}"
    varsayilan_aciklama = f"{tarih_str} gunluk mac ozetleri ve skorlari."

    title = ""
    description = ""

    try:
        meta_ws = spreadsheet.worksheet("YouTube_Meta")
        title = (meta_ws.acell("A2").value or "").strip()
        description = (meta_ws.acell("B2").value or "").strip()
    except gspread.WorksheetNotFound:
        pass

    if not title and satirlar:
        son_satir = satirlar[-1]
        if len(son_satir) >= 2:
            title = (son_satir[0] or "").strip()
            description = (son_satir[1] or "").strip()

    final_title = (title or varsayilan_baslik)[:100]
    final_description = (description or varsayilan_aciklama)[:5000]
    return final_title, final_description


def meta_json_yaz(title: str, description: str) -> None:
    CIKTI_KLASORU.mkdir(parents=True, exist_ok=True)
    payload = {
        "title": title,
        "description": description,
        "updated_at": datetime.now().isoformat(),
    }
    with open(META_DOSYASI, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"Meta dosyasi yazildi: {META_DOSYASI}")


def satirlari_bol(draw: ImageDraw.ImageDraw, metin: str, font, max_genislik: int) -> list[str]:
    kelimeler = metin.split()
    if not kelimeler:
        return []
    satirlar: list[str] = []
    aktif = kelimeler[0]
    for kelime in kelimeler[1:]:
        deneme = f"{aktif} {kelime}"
        bbox = draw.textbbox((0, 0), deneme, font=font)
        if (bbox[2] - bbox[0]) <= max_genislik:
            aktif = deneme
        else:
            satirlar.append(aktif)
            aktif = kelime
    satirlar.append(aktif)
    return satirlar


def sahne_gorseli_uret(
    baslik: str,
    mac_satirlari: list[str],
    altyazi: str,
    cikti_yolu: Path,
    arka_plan_yolu: Path | None = None,
) -> None:
    if arka_plan_yolu and arka_plan_yolu.exists():
        img = Image.open(arka_plan_yolu).convert("RGBA").resize((GENISLIK, YUKSEKLIK))
    else:
        img = Image.new("RGBA", (GENISLIK, YUKSEKLIK), (14, 24, 38, 255))

    overlay = Image.new("RGBA", (GENISLIK, YUKSEKLIK), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Ust sol skor/ozet karti
    font_baslik = font_bul(46)
    font_mac = font_bul(36)
    font_altyazi = font_bul(34)

    kart_satirlari = [baslik] + mac_satirlari[:8]
    kart_yukseklik = 40 + len(kart_satirlari) * 52
    draw.rounded_rectangle(
        (56, 48, 980, 48 + kart_yukseklik),
        radius=20,
        fill=(10, 15, 24, 195),
    )

    y_kart = 68
    for idx, satir in enumerate(kart_satirlari):
        renk = (255, 214, 10, 255) if idx == 0 else (245, 248, 252, 255)
        f = font_baslik if idx == 0 else font_mac
        draw.text((84, y_kart), satir, font=f, fill=renk)
        y_kart += 54 if idx == 0 else 48

    # Alt yazi: YouTube oynatici cubugu ve sag alt butonlarla cakismamasi icin yukarida
    satir_listesi = satirlari_bol(draw, altyazi, font_altyazi, GENISLIK - 220)[-2:]
    if satir_listesi:
        band_yukseklik = 24 + len(satir_listesi) * 48
        # Alt kenardan 150px bosluk birak (oynatici cubugu + kontrol simgeleri guvenli bolgesi)
        band_alt = YUKSEKLIK - 150
        band_ust = band_alt - band_yukseklik
        draw.rounded_rectangle(
            (72, band_ust, GENISLIK - 72, band_alt),
            radius=16,
            fill=(8, 12, 18, 215),
        )
        y_alt = band_ust + 14
        for satir in satir_listesi:
            bbox = draw.textbbox((0, 0), satir, font=font_altyazi)
            metin_gen = bbox[2] - bbox[0]
            x_alt = (GENISLIK - metin_gen) // 2
            draw.text((x_alt, y_alt), satir, font=font_altyazi, fill=(255, 255, 255, 255))
            y_alt += 46

    sonuc = Image.alpha_composite(img, overlay).convert("RGB")
    sonuc.save(cikti_yolu, "JPEG", quality=92)


def ses_uret(metin: str, mp3_yolu: Path) -> None:
    try:
        tts = gTTS(text=metin, lang="tr")
        tts.save(str(mp3_yolu))
        return
    except Exception as exc:
        print(f"gTTS basarisiz, espeak-ng deneniyor: {exc}")

    if shutil.which("espeak-ng"):
        wav_yolu = mp3_yolu.with_suffix(".wav")
        subprocess.run(
            ["espeak-ng", "-v", "tr", "-w", str(wav_yolu), metin],
            check=True,
        )
        subprocess.run(
            ["ffmpeg", "-y", "-i", str(wav_yolu), "-codec:a", "libmp3lame", str(mp3_yolu)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return

    raise RuntimeError("Ses uretilemedi: gTTS ve espeak-ng kullanilamadi.")


def ses_suresi_al(ses_yolu: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(ses_yolu),
    ]
    cikti = subprocess.check_output(cmd, text=True).strip()
    return max(float(cikti), 2.0)


def sahne_listesi_hazirla(veri_satirlari: list[list[str]], baslik: str) -> list[dict]:
    mac_satirlari: list[str] = []
    for satir in veri_satirlari:
        temiz = [hucre.strip() for hucre in satir if hucre and hucre.strip()]
        if temiz:
            mac_satirlari.append(" - ".join(temiz[:4]))

    if not mac_satirlari:
        mac_satirlari = ["Bugun icin kayitli mac sonucu bulunamadi."]

    parca_boyutu = 5
    sahneler: list[dict] = []
    toplam_parca = (len(mac_satirlari) + parca_boyutu - 1) // parca_boyutu

    for i in range(toplam_parca):
        grup = mac_satirlari[i * parca_boyutu : (i + 1) * parca_boyutu]
        sahne_baslik = f"{baslik} ({i + 1}/{toplam_parca})"
        anlatim = f"{i + 1}. bolum. " + ". ".join(grup)
        sahneler.append(
            {
                "baslik": sahne_baslik[:90],
                "mac_satirlari": grup,
                "anlatim": anlatim,
            }
        )
    return sahneler


def main() -> None:
    CIKTI_KLASORU.mkdir(parents=True, exist_ok=True)
    spreadsheet = sheet_baglan()
    ws = spreadsheet.sheet1
    tum_veriler = ws.get_all_values()
    veri_satirlari = tum_veriler[1:] if len(tum_veriler) > 1 else []

    title, description = meta_bilgilerini_al(spreadsheet, veri_satirlari)
    meta_json_yaz(title, description)

    arka_plan_adayi = KOK_DIZIN / "assets" / "bg.jpg"
    if not arka_plan_adayi.exists():
        arka_plan_adayi = KOK_DIZIN / "bg.jpg"
    arka_plan = arka_plan_adayi if arka_plan_adayi.exists() else None

    sahneler = sahne_listesi_hazirla(veri_satirlari, title)

    with tempfile.TemporaryDirectory() as gecici_dir:
        tmp = Path(gecici_dir)
        parca_videolar: list[Path] = []

        for idx, sahne in enumerate(sahneler, start=1):
            ses_yolu = tmp / f"ses_{idx}.mp3"
            resim_yolu = tmp / f"kare_{idx}.jpg"
            parca_mp4 = tmp / f"parca_{idx}.mp4"

            ses_uret(sahne["anlatim"], ses_yolu)
            sure = ses_suresi_al(ses_yolu) + 0.5
            sahne_gorseli_uret(
                baslik=sahne["baslik"],
                mac_satirlari=sahne["mac_satirlari"],
                altyazi=sahne["anlatim"],
                cikti_yolu=resim_yolu,
                arka_plan_yolu=arka_plan,
            )

            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-loop",
                    "1",
                    "-i",
                    str(resim_yolu),
                    "-i",
                    str(ses_yolu),
                    "-c:v",
                    "libx264",
                    "-tune",
                    "stillimage",
                    "-r",
                    str(FPS),
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-t",
                    f"{sure:.2f}",
                    "-shortest",
                    str(parca_mp4),
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            parca_videolar.append(parca_mp4)

        liste_dosyasi = tmp / "liste.txt"
        with open(liste_dosyasi, "w", encoding="utf-8") as f:
            for p in parca_videolar:
                f.write(f"file '{p.as_posix()}'\n")

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(liste_dosyasi),
                "-c",
                "copy",
                str(CIKTI_DOSYASI),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

    if not CIKTI_DOSYASI.exists():
        raise FileNotFoundError(f"Video uretilemedi: {CIKTI_DOSYASI}")
    print(f"Video hazir: {CIKTI_DOSYASI}")


if __name__ == "__main__":
    main()
