import glob
import os
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def find_video_file() -> str:
    explicit = os.getenv("VIDEO_PATH")
    if explicit and os.path.exists(explicit):
        return explicit

    candidates = [
        "output.mp4",
        "video.mp4",
        "final.mp4",
        "ozet.mp4",
    ]
    for name in candidates:
        if os.path.exists(name):
            return name

    mp4_files = sorted(glob.glob("*.mp4"))
    if not mp4_files:
        raise FileNotFoundError("Yuklenecek .mp4 dosyasi bulunamadi.")
    return mp4_files[-1]


def main() -> None:
    client_id = os.environ["YT_CLIENT_ID"]
    client_secret = os.environ["YT_CLIENT_SECRET"]
    refresh_token = os.environ["YT_REFRESH_TOKEN"]

    privacy_status = os.getenv("YT_PRIVACY", "unlisted")
    title = os.getenv("YT_TITLE", "Gunluk Futbol Ozeti")
    description = os.getenv(
        "YT_DESCRIPTION",
        "Google Sheets verilerinden otomatik uretilen futbol ozet videosu.",
    )
    category_id = os.getenv("YT_CATEGORY_ID", "17")  # 17 = Sports

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )

    youtube = build("youtube", "v3", credentials=creds)
    video_path = find_video_file()

    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "categoryId": category_id,
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(video_path, mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response["id"]
    print(f"Video ID: {video_id}")
    print(f"URL: https://youtu.be/{video_id}")


if __name__ == "__main__":
    main()
