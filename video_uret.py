import glob
import json
import os
import re
import shutil
import subprocess
import sys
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


def _espeak_ses_uret(metin: str, ses_dosyasi: Path) -> Optional[Path]:
    if not shutil.which("espeak-ng"):
        return None
    wav_dosyasi = ses_dosyasi.with_suffix(".wav")
    res = subprocess.run(
        ["espeak-ng", "-v", "tr", "-s", "155", "-w", str(wav_dosyasi), metin],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0 or not wav_dosyasi.exists():
        return None
    conv = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(wav_dosyasi),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(ses_dosyasi),
        ],
        capture_output=True,
        text=True,
    )
    wav_dosyasi.unlink(missing_ok=True)
    if conv.returncode == 0 and ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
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
            print(f"Uyari: gTTS ses uretimi basarisiz ({exc}), espeak-ng deneniyor.")
    else:
        print(f"Uyari: gTTS kullanilamiyor ({GTTS_IMPORT_ERROR}), espeak-ng deneniyor.")

    espeak_cikti = _espeak_ses_uret(metin, ses_dosyasi)
    if espeak_cikti:
        print("Bilgi: Ses espeak-ng ile uretildi.")
        return espeak_cikti

    print("Uyari: Ses uretilemedi, sessiz yedek sese geciliyor.")
    return _sessiz_ses_uret(ses_dosyasi, sure_sn=toplam_sure)


def _font_yukle(boyut: int):
    font_adaylari = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ]
    for f in font_adaylari:
        if Path(f).exists():
            try:
                return ImageFont.truetype(f, boyut)
            except OSError:
                continue
    return ImageFont.load_default()


def _metin_genisligi(draw: ImageDraw.ImageDraw, metin: str, font) -> int:
    bbox = draw.textbbox((0, 0), metin, font=font)
    return max(0, bbox[2] - bbox[0])


def _satirlara_bol(draw: ImageDraw.ImageDraw, metin: str, font, max_genislik: int) -> list[str]:
    kelimeler = " ".join(metin.split()).split()
    if not kelimeler:
        return []

    satirlar: list[str] = []
    aktif = ""

    for kelime in kelimeler:
        aday = f"{aktif} {kelime}".strip()
        if _metin_genisligi(draw, aday, font) <= max_genislik:
            aktif = aday
            continue

        if aktif:
            satirlar.append(aktif)
            aktif = ""

        if _metin_genisligi(draw, kelime, font) <= max_genislik:
            aktif = kelime
        else:
            parca = ""
            for ch in kelime:
                aday_ch = parca + ch
                if _metin_genisligi(draw, aday_ch, font) <= max_genislik:
                    parca = aday_ch
                else:
                    if parca:
                        satirlar.append(parca)
                    parca = ch
            aktif = parca

    if aktif:
        satirlar.append(aktif)
    return satirlar


def _metin_kutusu_planla(
    draw: ImageDraw.ImageDraw,
    metin: str,
    max_genislik: int,
    max_yukseklik: int,
    font_max: int,
    font_min: int,
    satir_carpani: float = 1.26,
):
    secilen_font = _font_yukle(font_min)
    secilen_satirlar: list[str] = []
    satir_h = font_min
    toplam_yazi_h = 0

    for boyut in range(font_max, font_min - 1, -2):
        font = _font_yukle(boyut)
        satirlar = _satirlara_bol(draw, metin, font, max_genislik)
        bbox = draw.textbbox((0, 0), "AgŞğİıÖöÜüÇç", font=font)
        h = max(1, int((bbox[3] - bbox[1]) * satir_carpani))
        toplam_h = len(satirlar) * h

        secilen_font = font
        secilen_satirlar = satirlar
        satir_h = h
        toplam_yazi_h = toplam_h

        if toplam_h <= max_yukseklik:
            break

    max_satir = max(1, max_yukseklik // max(1, satir_h))
    if len(secilen_satirlar) > max_satir:
        secilen_satirlar = secilen_satirlar[:max_satir]
        son = secilen_satirlar[-1]
        while len(son) > 1:
            aday = son[:-1].rstrip() + "..."
            if _metin_genisligi(draw, aday, secilen_font) <= max_genislik:
                secilen_satirlar[-1] = aday
                break
            son = son[:-1]
        toplam_yazi_h = len(secilen_satirlar) * satir_h

    return secilen_font, secilen_satirlar, satir_h, toplam_yazi_h


def _parcalara_bol(metin: str, cumle_modu: bool = False) -> list[str]:
    temiz = (metin or "").strip()
    if not temiz:
        return []

    if "|" in temiz or "\n" in temiz:
        parcalar = [p.strip() for p in re.split(r"[|\n]+", temiz) if p.strip()]
        if parcalar:
            return parcalar

    if cumle_modu:
        cumleler = [c.strip() for c in re.split(r"(?<=[.!?])\s+", temiz) if c.strip()]
        if cumleler:
            return cumleler

    return [temiz]


def _mac_bloklari_hazirla(skor_metni: str, spiker_metni: str) -> list[Tuple[str, str]]:
    skorlar = _parcalara_bol(skor_metni, cumle_modu=False)
    spikerler = _parcalara_bol(spiker_metni, cumle_modu=True)

    adet = max(len(skorlar), len(spikerler), 1)
    bloklar: list[Tuple[str, str]] = []

    for i in range(adet):
        s_skor = skorlar[i] if i < len(skorlar) else (skorlar[-1] if skorlar else "")
        if i < len(spikerler):
            s_spiker = spikerler[i]
        elif spikerler:
            # Spiker cümlesi maç sayısından azsa boş bırakmak yerine son cümleyi kullan
            s_spiker = ""
        else:
            s_spiker = ""
        bloklar.append((s_skor, s_spiker))

    return bloklar


def _dikey_gradyan_ciz(overlay: Image.Image, y0: int, y1: int, ust_alpha: int, alt_alpha: int) -> None:
    draw = ImageDraw.Draw(overlay, "RGBA")
    genislik = overlay.width
    yukseklik = max(1, y1 - y0)
    for dy in range(yukseklik):
        oran = dy / max(1, yukseklik - 1)
        alpha = int(ust_alpha + (alt_alpha - ust_alpha) * oran)
        y = y0 + dy
        draw.line([(0, y), (genislik, y)], fill=(8, 14, 24, alpha))


def gorsellere_metin_ekle(
    gorsel_yollari: list[Path],
    out_dir: Path,
    skor_metni: str,
    spiker_metni: str,
) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    islenecekler: list[Path] = []

    genislik, yukseklik = 1920, 1080
    kenar_x = 70
    metin_genislik = genislik - 2 * kenar_x

    bloklar = _mac_bloklari_hazirla(skor_metni, spiker_metni)
    toplam_kare = max(len(gorsel_yollari), len(bloklar))

    print(f"Olusturulacak kare sayisi: {toplam_kare} (gorsel={len(gorsel_yollari)}, mac_blok={len(bloklar)})")

    for idx in range(toplam_kare):
        img_path = gorsel_yollari[idx % len(gorsel_yollari)]
        blok_skor, blok_spiker = bloklar[idx % len(bloklar)]

        with Image.open(img_path) as im:
            frame = im.convert("RGB").resize((genislik, yukseklik), Image.Resampling.LANCZOS)

        overlay = Image.new("RGBA", (genislik, yukseklik), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay, "RGBA")

        # Üst bölüm: hafif şeffaf gradyan + konturlu skor/başlık
        if blok_skor:
            font_s, satirlar_s, satir_h_s, toplam_h_s = _metin_kutusu_planla(
                draw=draw,
                metin=blok_skor,
                max_genislik=metin_genislik,
                max_yukseklik=170,
                font_max=52,
                font_min=28,
            )
            grad_alt = min(yukseklik // 2, toplam_h_s + 110)
            _dikey_gradyan_ciz(overlay, 0, grad_alt, ust_alpha=155, alt_alpha=0)

            y_pos = 34
            for satir in satirlar_s:
                draw.text(
                    (kenar_x, y_pos),
                    satir,
                    font=font_s,
                    fill=(255, 255, 255, 255),
                    stroke_width=3,
                    stroke_fill=(0, 0, 0, 210),
                )
                y_pos += satir_h_s

        # Alt bölüm: hafif şeffaf gradyan + konturlu spiker metni
        if blok_spiker:
            font_a, satirlar_a, satir_h_a, toplam_h_a = _metin_kutusu_planla(
                draw=draw,
                metin=blok_spiker,
                max_genislik=metin_genislik,
                max_yukseklik=210,
                font_max=38,
                font_min=22,
            )
            grad_ust = max(yukseklik // 2, yukseklik - (toplam_h_a + 120))
            _dikey_gradyan_ciz(overlay, grad_ust, yukseklik, ust_alpha=0, alt_alpha=175)

            y_pos = yukseklik - toplam_h_a - 42
            for satir in satirlar_a:
                draw.text(
                    (kenar_x, y_pos),
                    satir,
                    font=font_a,
                    fill=(245, 250, 255, 255),
                    stroke_width=2,
                    stroke_fill=(0, 0, 0, 215),
                )
                y_pos += satir_h_a

        birlesik = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        hedef = out_dir / f"frame_{idx + 1:03d}.png"
        birlesik.save(hedef, "PNG")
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
    print(f"Islenecek gorsel sayisi: {len(gorseller)}")
    kareler = gorsellere_metin_ekle(gorseller, skorlu_dir, skor_metni, spiker_metni)

    aktif_ses = ses_dosyasi_uret(spiker_metni, ses_dosyasi, len(kareler), kare_suresi_sn)
    if aktif_ses:
        print(f"Ses dosyasi olusturuldu: {aktif_ses} ({aktif_ses.stat().st_size} bayt)")
    else:
        print("Uyari: Ses dosyasi olusturulamadi; sessiz video olusturulacak.")

    print("Kareler olusturuldu, FFmpeg baslatiliyor...")
    video_birlestir(skorlu_dir, aktif_ses, cikti_dosyasi, kare_suresi_sn=kare_suresi_sn)

    if not cikti_dosyasi.exists() or cikti_dosyasi.stat().st_size == 0:
        raise RuntimeError(f"Video dosyasi olusturulamadi: {cikti_dosyasi}")

    print(f"Video hazir: {cikti_dosyasi} ({cikti_dosyasi.stat().st_size} bayt)")


if __name__ == "__main__":
    main()
