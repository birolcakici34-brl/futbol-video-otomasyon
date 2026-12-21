import json
import os
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

BASE_DIR = Path(__file__).resolve().parent


def main() -> None:
    video_raw = os.environ.get("VIDEO_PATH", "output/gunluk_ozet.mp4").strip()
    video_path = Path(video_raw)
    if not video_path.is_absolute():
        video_path = BASE_DIR / video_path

    if not video_path.exists():
        raise FileNotFoundError(f"Video dosyasi bulunamadi: {video_path}")

    client_id = os.environ.get("YT_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YT_REFRESH_TOKEN", "").strip()
    category_id = os.environ.get("YT_CATEGORY_ID", "17").strip() or "17"
    privacy_status = os.environ.get("YT_PRIVACY", "public").strip() or "public"

    if not all([client_id, client_secret, refresh_token]):
        raise RuntimeError("YT_CLIENT_ID, YT_CLIENT_SECRET veya YT_REFRESH_TOKEN eksik.")

    meta_path = video_path.parent / "meta.json"
    title = "Günün Maç Özetleri"
    description = "Günlük futbol maç özetleri."
    tags = ["futbol", "maç özeti"]

    if meta_path.exists():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        title = str(meta.get("title", title))[:100]
        description = str(meta.get("description", description))
        tags = list(meta.get("tags", tags))

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )

    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    print(f"YouTube yukleme tamamlandi. Video ID: {response.get('id')}")


if __name__ == "__main__":
    main()
