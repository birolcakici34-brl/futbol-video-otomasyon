import asyncio
import json
import os
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
import edge_tts

CIKTI_KLASORU = Path("cikti_videolar")
GECICI_KLASOR = Path("gecici_medya")
SES_DILI = "tr-TR-AhmetNeural"

ORNEK_VIDEO_ID = "FUT_20261203_092658"
ORNEK_SPIKER_METNI = (
    "Maçın kritik anları ve öne çıkan pozisyonları başlıyor. "
    "Hücum hattında kurulan baskı, savunma arkasına atılan derin toplar "
    "ve ceza sahası içindeki tehlikeli ataklarla heyecan giderek artıyor."
)
ORNEK_GORSEL_IDLER = {
    "k1": "1VwBd638pLJb9HSh5fujcPSo9MtkpHeAj",
    "k2": "1ql8hBIxvWOIi1AoogNaWx5ZkMuS-F1Ye",
    "k3": "1FfHZe0OVE3E_9auT6zqF7L9NzLaJ1QOB",
    "k4": "13cKJQxqYXOgo1bEugxa_Z1L_GIKaOtiZ",
    "k5": "1vmz3O0gE1_vBkFhnQWlfC8NEOU2HOH58",
    "k6": "1zHKw3KyHbnbSDQKww7L5zAe_t3NfmbCH",
}


def drive_gorsel_idler_getir(video_id: str, yedek_idler: dict | None = None) -> dict:
  api_url = os.environ.get("GORSEL_API_URL", "").strip()
  if not api_url:
    print("GORSEL_API_URL tanimli degil, yedek gorsel ID'leri kullaniliyor.")
    return dict(yedek_idler or {})

  ayirac = "&" if "?" in api_url else "?"
  hedef_url = f"{api_url}{ayirac}video_id={urllib.parse.quote(video_id)}"

  try:
    req = urllib.request.Request(
        hedef_url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
      ham_metin = resp.read().decode("utf-8")
      veri = json.loads(ham_metin)

    if isinstance(veri, dict) and veri.get("hata"):
      raise RuntimeError(f"Apps Script hatasi: {veri.get('mesaj')}")

    idler = veri.get("gorsel_idler") if isinstance(veri, dict) else {}
    if isinstance(idler, list):
      idler = {f"k{i + 1}": item for i, item in enumerate(idler) if item}

    if isinstance(idler, dict) and len(idler) > 0:
      print(f"Apps Script'ten {len(idler)} gorsel ID alindi.")
      return idler
  except Exception as exc:
    print(f"Uyari: Apps Script'ten ID alinamadi ({exc}). Yedek ID'ler kullanilacak.")

  return dict(yedek_idler or {})


def gorsel_indir_ve_donustur(file_id: str, hedef_jpg: Path) -> bool:
  indirme_url = f"https://drive.google.com/uc?export=download&id={file_id}"
  ham_dosya = hedef_jpg.with_suffix(".raw")

  try:
    req = urllib.request.Request(
        indirme_url, headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
      icerik = resp.read()

    if not icerik or icerik.lstrip().startswith(b"<!DOCTYPE") or b"<html" in icerik[:300].lower():
      print(f"Uyari: {file_id} icin gecerli gorsel bayti donmedi.")
      return False

    ham_dosya.write_bytes(icerik)

    cmd = [
        "ffmpeg",
        "-y",
        "-i",
        str(ham_dosya),
        "-vf",
        "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2:black,format=yuvj420p",
        "-q:v",
        "2",
        str(hedef_jpg),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0 and hedef_jpg.exists() and hedef_jpg.stat().st_size > 0:
      return True

    print(f"Uyari: FFmpeg gorsel donusturemedi ({file_id}): {res.stderr.strip()}")
    return False
  except Exception as exc:
    print(f"Uyari: Gorsel indirilemedi ({file_id}): {exc}")
    return False
  finally:
    if ham_dosya.exists():
      try:
        ham_dosya.unlink()
      except OSError:
        pass


async def ses_uret_async(metin: str, cikti_mp3: Path) -> None:
  communicate = edge_tts.Communicate(metin, SES_DILI)
  await communicate.save(str(cikti_mp3))


def ses_suresi_al(mp3_yolu: Path) -> float:
  cmd = [
      "ffprobe",
      "-v",
      "error",
      "-show_entries",
      "format=duration",
      "-of",
      "default=noprint_wrappers=1:nokey=1",
      str(mp3_yolu),
  ]
  res = subprocess.run(cmd, capture_output=True, text=True)
  try:
    sure = float((res.stdout or "").strip())
    return sure if sure > 1.0 else 10.0
  except ValueError:
    return 10.0


def video_paketi_uret(video_id: str, spiker_metni: str, gorsel_idler: dict) -> Path:
  CIKTI_KLASORU.mkdir(parents=True, exist_ok=True)
  GECICI_KLASOR.mkdir(parents=True, exist_ok=True)

  ses_dosyasi = GECICI_KLASOR / f"{video_id}_ses.mp3"
  asyncio.run(ses_uret_async(spiker_metni, ses_dosyasi))
  toplam_sure = ses_suresi_al(ses_dosyasi)

  sirali_anahtarlar = sorted(
      gorsel_idler.keys(),
      key=lambda k: int("".join(ch for ch in k if ch.isdigit()) or 9999),
  )

  hazir_gorseller: list[Path] = []
  for idx, anahtar in enumerate(sirali_anahtarlar, start=1):
    dosya_id = gorsel_idler.get(anahtar)
    if not dosya_id:
      continue
    hedef_jpg = GECICI_KLASOR / f"{video_id}_kare_{idx:02d}.jpg"
    if gorsel_indir_ve_donustur(str(dosya_id), hedef_jpg):
      hazir_gorseller.append(hedef_jpg)

  if not hazir_gorseller:
    raise RuntimeError("Hicbir gecerli JPEG gorsel hazirlanamadi.")

  kare_suresi = max(2.0, toplam_sure / len(hazir_gorseller))
  concat_listesi = GECICI_KLASOR / f"{video_id}_liste.txt"

  satirlar = []
  for jpg in hazir_gorseller:
    satirlar.append(f"file '{jpg.resolve().as_posix()}'")
    satirlar.append(f"duration {kare_suresi:.3f}")
  satirlar.append(f"file '{hazir_gorseller[-1].resolve().as_posix()}'")
  concat_listesi.write_text("\n".join(satirlar), encoding="utf-8")

  cikti_mp4 = CIKTI_KLASORU / f"{video_id}.mp4"
  ffmpeg_cmd = [
      "ffmpeg",
      "-y",
      "-f",
      "concat",
      "-safe",
      "0",
      "-i",
      str(concat_listesi),
      "-i",
      str(ses_dosyasi),
      "-c:v",
      "libx264",
      "-pix_fmt",
      "yuv420p",
      "-c:a",
      "aac",
      "-b:a",
      "192k",
      "-shortest",
      str(cikti_mp4),
  ]
  sonuc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True)
  if sonuc.returncode != 0 or not cikti_mp4.exists():
    raise RuntimeError(f"FFmpeg video uretim hatasi: {sonuc.stderr.strip()}")

  print(f"Video basariyla uretildi: {cikti_mp4}")
  return cikti_mp4


if __name__ == "__main__":
  guncel_gorsel_idler = drive_gorsel_idler_getir(
      ORNEK_VIDEO_ID, yedek_idler=ORNEK_GORSEL_IDLER
  )
  video_paketi_uret(ORNEK_VIDEO_ID, ORNEK_SPIKER_METNI, guncel_gorsel_idler)
