import json
import os
from datetime import datetime
from pathlib import Path

import gspread
from google.oauth2.service_account import Credentials

KOK_DIZIN = Path(__file__).resolve().parent
CIKTI_KLASORU = KOK_DIZIN / "output"
CIKTI_DOSYASI = CIKTI_KLASORU / "gunluk_ozet.mp4"
META_DOSYASI = CIKTI_KLASORU / "meta.json"

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
]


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


def meta_bilgilerini_al(spreadsheet: gspread.Spreadsheet, satirlar: list[list[str]]) -> tuple[str, str]:
    """
    Oncelik sirasi:
    1) Varsa 'YouTube_Meta' sayfasindaki A2 (baslik) ve B2 (aciklama) hucreleri
    2) Yoksa ana sayfanin ilk veri satirindaki baslik/aciklama sutunlari
    3) Bos kalirsa tarihli yedek metin
    """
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
        # Mevcut Sheet yapisina gore sutun indeksini buradan uyarlayin
        ilk_satir = satirlar[-1]
        if len(ilk_satir) >= 2:
            title = (ilk_satir[0] or "").strip()
            description = (ilk_satir[1] or "").strip()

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


def main() -> None:
    CIKTI_KLASORU.mkdir(parents=True, exist_ok=True)
    spreadsheet = sheet_baglan()
    ws = spreadsheet.sheet1
    tum_veriler = ws.get_all_values()
    veri_satirlari = tum_veriler[1:] if len(tum_veriler) > 1 else []

    title, description = meta_bilgilerini_al(spreadsheet, veri_satirlari)
    meta_json_yaz(title, description)

    # Buraya kendi mevcut kare/ses/FFmpeg uretim kodunuzu baglayin.
    # Cikti kesin olarak CIKTI_DOSYASI (output/gunluk_ozet.mp4) yoluna yazilmalidir.
    if not CIKTI_DOSYASI.exists():
        raise FileNotFoundError(f"Video uretilemedi: {CIKTI_DOSYASI}")
    print(f"Video hazir: {CIKTI_DOSYASI}")


if __name__ == "__main__":
    main()
