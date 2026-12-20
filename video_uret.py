import asyncio
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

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
    import edge_tts  # type: ignore

    EDGE_TTS_AVAILABLE = True
except Exception:
    edge_tts = None  # type: ignore
    EDGE_TTS_AVAILABLE = False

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
EDGE_VOICE = os.environ.get("TTS_VOICE", "tr-TR-AhmetNeural").strip() or "tr-TR-AhmetNeural"
MAC_SAYFA_BOYUTU = 4

LIG_TAKMA_ADLARI = {
    "PL": "PREMIER LIG",
    "PREMIER": "PREMIER LIG",
    "PREMIER LIG": "PREMIER LIG",
    "LALIGA": "LA LIGA",
    "LA LIGA": "LA LIGA",
    "SERIEA": "SERIE A",
    "SERIE A": "SERIE A",
    "BUNDESLIGA": "BUNDESLIGA",
    "LIGUE1": "LIGUE 1",
    "LIGUE 1": "LIGUE 1",
    "SL": "TRENDYOL SUPER LIG",
    "SUPER LIG": "TRENDYOL SUPER LIG",
}


def sheets_metinlerini_al(
    sheet_name: str = SHEET_NAME,
    worksheet_name: str = WORKSHEET_NAME,
    sa_json_env: str = SA_ENV_VAR,
) -> tuple[str, str]:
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


def _medya_suresi_al(dosya: Path) -> float:
    if not dosya.exists() or dosya.stat().st_size == 0:
        return 0.0
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(dosya),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        try:
            return max(0.0, float(res.stdout.strip()))
        except ValueError:
            pass
    return 0.0


def _sessiz_ses_uret(ses_dosyasi: Path, sure_sn: float = 55.0) -> Optional[Path]:
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=mono",
        "-t",
        f"{max(6.0, sure_sn):.2f}",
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


async def _edge_tts_kaydet(metin: str, ses_dosyasi: Path, voice: str) -> None:
    communicate = edge_tts.Communicate(text=metin, voice=voice, rate="+0%")
    await communicate.save(str(ses_dosyasi))


def _espeak_ses_uret(metin: str, ses_dosyasi: Path) -> Optional[Path]:
    if not shutil.which("espeak-ng"):
        return None
    wav_dosyasi = ses_dosyasi.with_suffix(".wav")
    res = subprocess.run(
        ["espeak-ng", "-v", "tr", "-s", "145", "-w", str(wav_dosyasi), metin],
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


def ses_dosyasi_uret(spiker_metni: str, ses_dosyasi: Path, hedef_sure_sn: float) -> Optional[Path]:
    ses_dosyasi.parent.mkdir(parents=True, exist_ok=True)
    metin = " ".join(spiker_metni.split()).strip()

    if not metin:
        print("Uyari: Spiker metni bos, sessiz yedek sese geciliyor.")
        return _sessiz_ses_uret(ses_dosyasi, sure_sn=hedef_sure_sn)

    if EDGE_TTS_AVAILABLE:
        try:
            asyncio.run(_edge_tts_kaydet(metin, ses_dosyasi, EDGE_VOICE))
            if ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
                print(f"Bilgi: Ses edge-tts ({EDGE_VOICE}) ile uretildi.")
                return ses_dosyasi
        except Exception as exc:
            print(f"Uyari: edge-tts basarisiz ({exc}), gTTS deneniyor.")

    if GTTS_AVAILABLE:
        try:
            tts = gTTS(text=metin, lang="tr", slow=False)
            tts.save(str(ses_dosyasi))
            if ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
                print("Bilgi: Ses gTTS ile uretildi.")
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
    return _sessiz_ses_uret(ses_dosyasi, sure_sn=hedef_sure_sn)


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
    satirlar: list[str] = []
    for paragraf in metin.split("\n"):
        kelimeler = " ".join(paragraf.split()).split()
        if not kelimeler:
            continue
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
    satir_carpani: float = 1.28,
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


def _lig_adi_normalize(etiket: str) -> str:
    temiz = re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü ]+", " ", etiket).strip().upper()
    temiz = " ".join(temiz.split())
    return LIG_TAKMA_ADLARI.get(temiz, temiz or "DIGER MACLAR")


def _lig_sayfalari_hazirla(
    skor_metni: str,
    spiker_metni: str,
    sayfa_boyutu: int = MAC_SAYFA_BOYUTU,
) -> list[tuple[str, str, str, int]]:
    """Dondurulen eleman: (baslik, skor_metni_sayfa, spiker_metni_sayfa, mac_sayisi)"""
    ham_skorlar = _parcalara_bol(skor_metni, cumle_modu=False)
    spikerler = _parcalara_bol(spiker_metni, cumle_modu=True)

    gruplar: dict[str, list[str]] = {}
    sira: list[str] = []

    for item in ham_skorlar:
        if ":" in item:
            sol, sag = item.split(":", 1)
            lig = _lig_adi_normalize(sol)
            mac = sag.strip()
        else:
            m = re.match(r"^\[([^\]]+)\]\s*(.+)$", item)
            if m:
                lig = _lig_adi_normalize(m.group(1))
                mac = m.group(2).strip()
            else:
                lig = "GENEL OZET"
                mac = item.strip()

        if lig not in gruplar:
            gruplar[lig] = []
            sira.append(lig)
        if mac:
            gruplar[lig].append(mac)

    if not sira:
        sira = ["GENEL OZET"]
        gruplar["GENEL OZET"] = [skor_metni.strip()] if skor_metni.strip() else []

    sayfalar: list[tuple[str, str, list[str]]] = []
    for lig in sira:
        maclar = gruplar[lig] or [""]
        parca_sayisi = max(1, (len(maclar) + sayfa_boyutu - 1) // sayfa_boyutu)
        for p_idx in range(parca_sayisi):
            dilim = [m for m in maclar[p_idx * sayfa_boyutu : (p_idx + 1) * sayfa_boyutu] if m]
            baslik = lig if parca_sayisi == 1 else f"{lig} ({p_idx + 1}/{parca_sayisi})"
            sayfalar.append((baslik, "\n".join(dilim), dilim))

    toplam_sayfa = len(sayfalar)
    spiker_sayfalari = [""] * toplam_sayfa
    if spikerler:
        for i, cumle in enumerate(spikerler):
            hedef = min(i * toplam_sayfa // len(spikerler), toplam_sayfa - 1)
            spiker_sayfalari[hedef] = f"{spiker_sayfalari[hedef]} {cumle}".strip()

    return [
        (baslik, skor_sayfa, spiker_sayfalari[idx], len(dilim))
        for idx, (baslik, skor_sayfa, dilim) in enumerate(sayfalar)
    ]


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
) -> list[tuple[Path, float]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    islenecekler: list[tuple[Path, float]] = []

    genislik, yukseklik = 1920, 1080
    kenar_x = 70
    metin_genislik = genislik - 2 * kenar_x

    sayfalar = _lig_sayfalari_hazirla(skor_metni, spiker_metni, sayfa_boyutu=MAC_SAYFA_BOYUTU)
    print(f"Olusturulacak sayfa sayisi: {len(sayfalar)} (gorsel={len(gorsel_yollari)})")

    for idx, (baslik, lig_skorlar, lig_spiker, mac_sayisi) in enumerate(sayfalar):
        img_path = gorsel_yollari[idx % len(gorsel_yollari)]

        with Image.open(img_path) as im:
            frame = im.convert("RGB").resize((genislik, yukseklik), Image.Resampling.LANCZOS)

        overlay = Image.new("RGBA", (genislik, yukseklik), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay, "RGBA")

        ust_icerik_h = 0
        font_l, satirlar_l, satir_h_l = None, [], 0
        if baslik:
            font_l, satirlar_l, satir_h_l, toplam_h_l = _metin_kutusu_planla(
                draw=draw,
                metin=baslik,
                max_genislik=metin_genislik,
                max_yukseklik=90,
                font_max=54,
                font_min=34,
            )
            ust_icerik_h += toplam_h_l + 18

        font_s, satirlar_s, satir_h_s = None, [], 0
        if lig_skorlar:
            font_s, satirlar_s, satir_h_s, toplam_h_s = _metin_kutusu_planla(
                draw=draw,
                metin=lig_skorlar,
                max_genislik=metin_genislik,
                max_yukseklik=300,
                font_max=42,
                font_min=26,
            )
            ust_icerik_h += toplam_h_s

        if ust_icerik_h > 0:
            grad_alt = min(yukseklik // 2 + 120, ust_icerik_h + 120)
            _dikey_gradyan_ciz(overlay, 0, grad_alt, ust_alpha=165, alt_alpha=0)

            y_pos = 34
            for satir in satirlar_l:
                draw.text(
                    (kenar_x, y_pos),
                    satir,
                    font=font_l,
                    fill=(255, 215, 0, 255),
                    stroke_width=3,
                    stroke_fill=(0, 0, 0, 220),
                )
                y_pos += satir_h_l

            if satirlar_l and satirlar_s:
                y_pos += 10

            for satir in satirlar_s:
                draw.text(
                    (kenar_x, y_pos),
                    satir,
                    font=font_s,
                    fill=(255, 255, 255, 255),
                    stroke_width=2,
                    stroke_fill=(0, 0, 0, 220),
                )
                y_pos += satir_h_s

        if lig_spiker:
            font_a, satirlar_a, satir_h_a, toplam_h_a = _metin_kutusu_planla(
                draw=draw,
                metin=lig_spiker,
                max_genislik=metin_genislik,
                max_yukseklik=220,
                font_max=36,
                font_min=22,
            )
            grad_ust = max(yukseklik // 2, yukseklik - (toplam_h_a + 120))
            _dikey_gradyan_ciz(overlay, grad_ust, yukseklik, ust_alpha=0, alt_alpha=180)

            y_pos = yukseklik - toplam_h_a - 40
            for satir in satirlar_a:
                draw.text(
                    (kenar_x, y_pos),
                    satir,
                    font=font_a,
                    fill=(245, 250, 255, 255),
                    stroke_width=2,
                    stroke_fill=(0, 0, 0, 220),
                )
                y_pos += satir_h_a

        birlesik = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        hedef = out_dir / f"frame_{idx + 1:03d}.png"
        birlesik.save(hedef, "PNG")

        # 4'lu sayfalarda ~55 sn bandina yaklasmak icin dengeli sure
        sure_sn = max(7.0, min(16.0, 5.5 + mac_sayisi * 1.9))
        islenecekler.append((hedef, sure_sn))

    return islenecekler


def video_birlestir(
    kare_sure_listesi: list[tuple[Path, float]],
    ses_dosyasi: Optional[Path],
    cikti_dosyasi: Path,
) -> None:
    cikti_dosyasi.parent.mkdir(parents=True, exist_ok=True)
    concat_dosyasi = cikti_dosyasi.parent / "concat_listesi.txt"

    toplam_video_sn = sum(sure for _, sure in kare_sure_listesi)
    satirlar: list[str] = []
    for kare_yolu, sure_sn in kare_sure_listesi:
        satirlar.append(f"file '{kare_yolu.resolve().as_posix()}'")
        satirlar.append(f"duration {sure_sn:.2f}")
    if kare_sure_listesi:
        satirlar.append(f"file '{kare_sure_listesi[-1][0].resolve().as_posix()}'")
    concat_dosyasi.write_text("\n".join(satirlar), encoding="utf-8")

    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_dosyasi),
    ]

    if ses_dosyasi and ses_dosyasi.exists() and ses_dosyasi.stat().st_size > 0:
        ses_sn = _medya_suresi_al(ses_dosyasi)
        cmd.extend(["-i", str(ses_dosyasi)])
        if ses_sn > 0 and ses_sn < toplam_video_sn:
            # Ses kisa kalirsa videoyu kesmek yerine sonuna sessizlik ekle
            cmd.extend(
                [
                    "-af",
                    f"apad=whole_dur={toplam_video_sn:.2f}",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-t",
                    f"{toplam_video_sn:.2f}",
                ]
            )
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k", "-shortest"])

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
    print(f"edge-tts kullanilabilir mi: {EDGE_TTS_AVAILABLE} (ses: {EDGE_VOICE})")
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

    print(f"Islenecek gorsel sayisi: {len(gorseller)}")
    kare_sure_listesi = gorsellere_metin_ekle(gorseller, skorlu_dir, skor_metni, spiker_metni)
    toplam_sure = sum(sure for _, sure in kare_sure_listesi)

    aktif_ses = ses_dosyasi_uret(spiker_metni, ses_dosyasi, toplam_sure)
    if aktif_ses:
        print(f"Ses dosyasi olusturuldu: {aktif_ses} ({aktif_ses.stat().st_size} bayt)")
    else:
        print("Uyari: Ses dosyasi olusturulamadi; sessiz video olusturulacak.")

    print("Kareler olusturuldu, FFmpeg baslatiliyor...")
    video_birlestir(kare_sure_listesi, aktif_ses, cikti_dosyasi)

    if not cikti_dosyasi.exists() or cikti_dosyasi.stat().st_size == 0:
        raise RuntimeError(f"Video dosyasi olusturulamadi: {cikti_dosyasi}")

    print(f"Video hazir: {cikti_dosyasi} ({cikti_dosyasi.stat().st_size} bayt)")


if __name__ == "__main__":
    main()
