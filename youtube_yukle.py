import glob
import json
import os
from pathlib import Path

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def find_video_file() -> Path:
    explicit = os.getenv("VIDEO_PATH", "").strip()
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p.resolve()
        raise FileNotFoundError(f"VIDEO_PATH bulunamadi: {explicit}")

    default_path = Path("output/gunluk_ozet.mp4")
    if default_path.exists():
        return default_path.resolve()

    candidates = [Path(x) for x in glob.glob("**/*.mp4", recursive=True)]
    if not candidates:
        raise FileNotFoundError("Yuklenecek .mp4 dosyasi bulunamadi.")
    return max(candidates, key=lambda p: p.stat().st_mtime).resolve()


def load_metadata(video_path: Path) -> tuple[str, str, str]:
    meta_path = video_path.parent / "meta.json"
    title = os.getenv("YT_TITLE", "Gunluk Futbol Ozeti").strip()
    description = os.getenv("YT_DESCRIPTION", "Gunluk futbol ozeti videosu.").strip()
    privacy = os.getenv("YT_PRIVACY", "public").strip().lower()

    if privacy not in {"public", "unlisted", "private"}:
        privacy = "unlisted"

    if meta_path.exists():
        with open(meta_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
        if isinstance(meta.get("title"), str) and meta["title"].strip():
            title = meta["title"].strip()
        if isinstance(meta.get("description"), str) and meta["description"].strip():
            description = meta["description"].strip()

    return title[:100], description[:5000], privacy


def get_youtube_client():
    client_id = os.getenv("YT_CLIENT_ID", "").strip()
    client_secret = os.getenv("YT_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("YT_REFRESH_TOKEN", "").strip()

    if not all([client_id, client_secret, refresh_token]):
        raise EnvironmentError("YT_CLIENT_ID, YT_CLIENT_SECRET veya YT_REFRESH_TOKEN eksik.")

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )
    return build("youtube", "v3", credentials=creds)


def main() -> None:
    video_path = find_video_file()
    title, description, privacy = load_metadata(video_path)
    youtube = get_youtube_client()

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": os.getenv("YT_CATEGORY_ID", "17"),  # 17 = Sports
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    print(f"Video ID: {video_id}")
    print(f"URL: https://www.youtube.com/watch?v={video_id}")
    print(f"Baslik: {title}")
    print(f"Gizlilik: {privacy}")


if __name__ == "__main__":
    main()
