import os
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

IN_DIR = Path("assets/gorseller")
WORK_DIR = Path("work/skorlu")
OUT_FILE = Path("output/gunluk_ozet.mp4")

WORK_DIR.mkdir(parents=True, exist_ok=True)
OUT_FILE.parent.mkdir(parents=True, exist_ok=True)

skor_metni = os.environ.get("SKOR_METNI", "").strip()
spiker_metni = os.environ.get("SPIKER_METNI", "").strip()

images = sorted(
    [p for p in IN_DIR.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"}]
)
if not images:
    raise RuntimeError("Islenecek gorsel bulunamadi.")

# 1. Her gorsele skor paneli bas
for idx, img_path in enumerate(images, start=1):
    im = Image.open(img_path).convert("RGB")
    draw = ImageDraw.Draw(im)
    w, h = im.size
    bar_h = max(80, int(h * 0.14))
    draw.rectangle([0, h - bar_h, w, h], fill=(15, 23, 42))
    font = ImageFont.load_default()
    label = skor_metni if skor_metni else f"Gorsel {idx}"
    draw.text((24, h - bar_h + 20), label[:140], fill=(255, 255, 255), font=font)
    im.save(WORK_DIR / f"frame_{idx:03d}.png")

# 2. Gorselleri video klibine cevir
frame_video = WORK_DIR / "klib.mp4"
subprocess.run(
    [
        "ffmpeg", "-y",
        "-framerate", "1/4",
        "-i", str(WORK_DIR / "frame_%03d.png"),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        str(frame_video),
    ],
    check=True,
)

# 3. Spiker metnini seslendirip (ornegin edge-tts ile work/spiker.mp3) videoya ekle
ses_dosyasi = WORK_DIR / "spiker.mp3"
if spiker_metni and ses_dosyasi.exists():
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(frame_video),
            "-i", str(ses_dosyasi),
            "-c:v", "copy",
            "-c:a", "aac",
            "-shortest",
            str(OUT_FILE),
        ],
        check=True,
    )
else:
    OUT_FILE.write_bytes(frame_video.read_bytes())

print("Video hazir:", OUT_FILE)
