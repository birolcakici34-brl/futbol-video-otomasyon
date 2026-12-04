import os
import re
import asyncio
import subprocess
import requests
from mutagen.mp3 import MP3
import edge_tts

# ==========================================
# AYARLAR
# ==========================================
VOICE = "tr-TR-AhmetNeural"  # Alternatif kadın sesi: "tr-TR-EmelNeural"
OUTPUT_DIR = "cikti_videolar"
TEMP_DIR = "gecici_calisma"
WIDTH = 1080   # Shorts / Reels için 1080, yatay video için 1920 yapabilirsin
HEIGHT = 1920  # Shorts / Reels için 1920, yatay video için 1080 yapabilirsin
FPS = 30


def drive_dosyasi_indir(file_id: str, hedef_yol: str) -> bool:
    """Genel erişimli veya bağlantıyla açılabilen Drive dosyasını indirir."""
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    try:
        resp = requests.get(url, timeout=30)
        if resp.status_code == 200 and len(resp.content) > 1000:
            with open(hedef_yol, "wb") as f:
                f.write(resp.content)
            return True
    except Exception as e:
        print(f"Drive indirme hatasi ({file_id}): {e}")
    return False


async def metni_seslendir(metin: str, mp3_yolu: str, voice: str = VOICE):
    """SPIKER_METNI değerini MP3 ses dosyasına dönüştürür."""
    communicate = edge_tts.Communicate(text=metin, voice=voice)
    await communicate.save(mp3_yolu)


def ses_suresi_al(mp3_yolu: str) -> float:
    """MP3 dosyasının süresini saniye cinsinden döndürür."""
    audio = MP3(mp3_yolu)
    return float(audio.info.length)


def mp4_birlestir(gorsel_yollari: list, mp3_yolu: str, cikti_mp4: str):
    """Görselleri eşit sürelerle bölüp sesle birleştirerek MP4 üretir."""
    if not gorsel_yollari:
        raise ValueError("Birleştirilecek en az bir görsel yolu gerekli.")

    toplam_sure = ses_suresi_al(mp3_yolu)
    sahne_suresi = toplam_sure / len(gorsel_yollari)

    os.makedirs(TEMP_DIR, exist_ok=True)
    concat_list_yolu = os.path.join(TEMP_DIR, "concat_list.txt")

    with open(concat_list_yolu, "w", encoding="utf-8") as f:
        for gorsel in gorsel_yollari:
            tam_yol = os.path.abspath(gorsel).replace("\\", "/")
            f.write(f"file '{tam_yol}'\n")
            f.write(f"duration {sahne_suresi:.4f}\n")
        # FFmpeg concat demuxer için son görselin tekrar eklenmesi önerilir
        son_yol = os.path.abspath(gorsel_yollari[-1]).replace("\\", "/")
        f.write(f"file '{son_yol}'\n")

    vf_filtre = (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=decrease,"
        f"pad={WIDTH}:{HEIGHT}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={FPS}"
    )

    komut = [
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_list_yolu,
        "-i", mp3_yolu,
        "-vf", vf_filtre,
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        cikti_mp4,
    ]

    subprocess.run(komut, check=True)


def video_paketi_uret(video_id: str, spiker_metni: str, gorsel_id_listesi: list):
    """Tek bir video paketini indirir, seslendirir ve MP4 olarak kaydeder."""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(TEMP_DIR, exist_ok=True)

    guvenli_id = re.sub(r"[^A-Za-z0-9_-]", "_", video_id)
    mp3_yolu = os.path.join(TEMP_DIR, f"{guvenli_id}.mp3")
    cikti_mp4 = os.path.join(OUTPUT_DIR, f"{guvenli_id}.mp4")

    print(f"[{video_id}] Seslendirme hazırlanıyor...")
    asyncio.run(metni_seslendir(spiker_metni, mp3_yolu))
    if isinstance(gorsel_id_listesi, dict):
        gorsel_id_listesi = list(gorsel_id_listesi.values())
    indirilen_gorseller = []
    for idx, file_id in enumerate(gorsel_id_listesi, start=1):
        yerel_gorsel = os.path.join(TEMP_DIR, f"{guvenli_id}_k{idx}.jpg")
        if os.path.exists(yerel_gorsel) or drive_dosyasi_indir(file_id, yerel_gorsel):
            indirilen_gorseller.append(yerel_gorsel)
        else:
            print(f"[{video_id}] Uyarı: k{idx} ({file_id}) indirilemedi, atlandı.")

    if not indirilen_gorseller:
        raise RuntimeError(f"[{video_id}] Hiç görsel indirilemedi, video üretilemedi.")

    print(f"[{video_id}] {len(indirilen_gorseller)} görsel ve ses birleştiriliyor...")
    mp4_birlestir(indirilen_gorseller, mp3_yolu, cikti_mp4)
    print(f"[{video_id}] Hazır -> {cikti_mp4}")
    return cikti_mp4

import json
import os
import urllib.parse
import urllib.request


def drive_gorsel_idler_getir(video_id: str, yedek_idler: dict | None = None) -> dict:
  api_url = os.environ.get("GORSEL_API_URL", "").strip()
  if not api_url:
    return yedek_idler or {}

  ayirac = "&" if "?" in api_url else "?"
  hedef_url = f"{api_url}{ayirac}video_id={urllib.parse.quote(video_id)}"

  req = urllib.request.Request(
      hedef_url, headers={"User-Agent": "Mozilla/5.0"}
  )
  with urllib.request.urlopen(req, timeout=30) as resp:
    veri = json.loads(resp.read().decode("utf-8"))

  if isinstance(veri, dict) and veri.get("hata"):
    raise RuntimeError(f"Apps Script hatasi: {veri.get('mesaj')}")

  idler = veri.get("gorsel_idler") if isinstance(veri, dict) else {}
  if not idler and yedek_idler:
    return yedek_idler
  return idler or {}

def drive_gorsel_idler_getir(video_id: str, yedek_idler: dict | None = None) -> dict:
  api_url = os.environ.get("GORSEL_API_URL", "").strip()
  if not api_url:
    return yedek_idler or {}

  ayirac = "&" if "?" in api_url else "?"
  hedef_url = f"{api_url}{ayirac}video_id={urllib.parse.quote(video_id)}"

  req = urllib.request.Request(
      hedef_url, headers={"User-Agent": "Mozilla/5.0"}
  )
  with urllib.request.urlopen(req, timeout=30) as resp:
    veri = json.loads(resp.read().decode("utf-8"))

  if isinstance(veri, dict) and veri.get("hata"):
    raise RuntimeError(f"Apps Script hatasi: {veri.get('mesaj')}")

  idler = veri.get("gorsel_idler") if isinstance(veri, dict) else {}
  if not idler and yedek_idler:
    return yedek_idler
  return idler or {}


def drive_gorsel_idler_getir(video_id: str, yedek_idler: dict | None = None) -> dict:
  api_url = os.environ.get("GORSEL_API_URL", "").strip()
  if not api_url:
    return yedek_idler or {}

  ayirac = "&" if "?" in api_url else "?"
  hedef_url = f"{api_url}{ayirac}video_id={urllib.parse.quote(video_id)}"

  req = urllib.request.Request(
      hedef_url, headers={"User-Agent": "Mozilla/5.0"}
  )
  with urllib.request.urlopen(req, timeout=30) as resp:
    veri = json.loads(resp.read().decode("utf-8"))

  if isinstance(veri, dict) and veri.get("hata"):
    raise RuntimeError(f"Apps Script hatasi: {veri.get('mesaj')}")

  idler = veri.get("gorsel_idler") if isinstance(veri, dict) else {}
  if not idler and yedek_idler:
    return yedek_idler
  return idler or {}

guncel_gorsel_idler = drive_gorsel_idler_getir(
    ornek_video_id, yedek_idler=ornek_gorsel_idler
)
video_paketi_uret(ornek_video_id, ornek_spiker_metni, ornek_gorsel_idler)
import json
import os
import urllib.parse
import urllib.request


def drive_gorsel_idler_getir(video_id: str, yedek_idler: dict | None = None) -> dict:
  api_url = os.environ.get("GORSEL_API_URL", "").strip()
  if not api_url:
    return yedek_idler or {}

  ayirac = "&" if "?" in api_url else "?"
  hedef_url = f"{api_url}{ayirac}video_id={urllib.parse.quote(video_id)}"

  req = urllib.request.Request(
      hedef_url, headers={"User-Agent": "Mozilla/5.0"}
  )
  with urllib.request.urlopen(req, timeout=30) as resp:
    veri = json.loads(resp.read().decode("utf-8"))

  if veri.get("hata"):
    raise RuntimeError(f"Apps Script hatasi: {veri.get('mesaj')}")

  idler = veri.get("gorsel_idler") or {}
  if not idler and yedek_idler:
    return yedek_idler
  return idler
