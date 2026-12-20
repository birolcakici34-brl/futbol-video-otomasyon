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


def _lig_adi_normalize(etiket: str) -> str:
    temiz = re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü ]+", " ", etiket).strip().upper()
    temiz = " ".join(temiz.split())
    return LIG_TAKMA_ADLARI.get(temiz, temiz or "DIGER MACLAR")


def _lig_bloklari_hazirla(skor_metni: str, spiker_metni: str) -> list[Tuple[str, str, str]]:
    """Dondurulen eleman: (lig_adi, skor_listesi_metni, spiker_metni)"""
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

    # Spiker cumlelerini lig sayisina esit dagit
    lig_sayisi = len(sira)
    spiker_gruplari = [""] * lig_sayisi
    if spikerler:
        for i, cumle in enumerate(spikerler):
            hedef_idx = min(i * lig_sayisi // len(spikerler), lig_sayisi - 1)
            spiker_gruplari[hedef_idx] = (
                f"{spiker_gruplari[hedef_idx]} {cumle}".strip()
            )

    sonuc: list[Tuple[str, str, str]] = []
    for idx, lig in enumerate(sira):
        skor_metni_lig = "\n".join(gruplar[lig])
        sonuc.append((lig, skor_metni_lig, spiker_gruplari[idx]))
    return sonuc
