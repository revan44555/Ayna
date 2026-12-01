# Ayna

Azərbaycanın açıq məlumat portallarının (opendata.az və Public Data Portal) keyfiyyətini hər gün avtomatik yoxlayan və nəticəni açıq hesabat saytında göstərən alət.

Sayt: https://revan44555.github.io/Ayna/

## Niyə lazımdır?

Portalda çoxlu dataset var, amma hansının təzə, işlək və tam təsvirli olduğu görünmür. Jurnalist, tələbə və ya tədqiqatçı köhnə məlumatı təzə kimi istifadə edə bilər. Ayna bu vəziyyəti şəffaf göstərir və dövlət qurumlarına yeniləmə üçün konkret rəqəmlər verir.

## Necə işləyir

1. **Python (`monitor.py`):** CKAN API ilə datasetləri çəkir, yoxlayır və `data/report.json` ilə CSV faylları yazır.
2. **Astro saytı (`site/`):** `data/report.json` faylını oxuyub statik hesabat saytı qurur.
3. **GitHub Actions:** hər gün yoxlamanı işlədir, nəticəni commit edir və saytı GitHub Pages-də yeniləyir.

Python və sayt arasında yeganə müqavilə `data/report.json` faylının strukturudur.

## Yoxlanılan göstəricilər

- Son yenilənmədən keçən gün sayı (365 gündən köhnə "köhnə" sayılır)
- Təsvirin olub-olmaması
- Lisenziyanın göstərilib-göstərilmədiyi
- Resursun (fayl və ya link) olub-olmaması
- İstəyə görə: resurs linklərinin açılıb-açılmadığı (`--check-links`)

## Yerli işə salma

```bash
git clone https://github.com/revan44555/Ayna.git
cd Ayna
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q
```

Kiçik canlı yoxlama (ilk 20 dataset):

```bash
python monitor.py --portal opendata.az --limit 20 --out data
```

Saytı yerli olaraq görmək:

```bash
cd site
npm install
npm run dev
```

## GitHub Pages-i aktivləşdirmək

Repozitoriyada **Settings → Pages → Source** bölməsində **GitHub Actions** seçin. Sonra Actions bölməsində "Yoxla və dərc et" workflow-unu əl ilə işlədin (Run workflow).

## Layihə strukturu

```
Ayna/
├── monitor.py                 # toplama və analiz
├── tests/                     # Python testləri
├── data/
│   ├── report.json            # saytın oxuduğu hesabat
│   ├── <portal>-latest.csv    # ətraflı nəticə
│   └── history/               # gündəlik snapshot-lar
├── site/                      # Astro saytı
└── .github/workflows/ayna.yml # gündəlik yoxlama və dərc
```

## Məhdudiyyətlər

- Köhnə dataset həmişə səhv deyil. Tarixi statistika dəyişmədən qala bilər.
- Yoxlama yalnız metadata və linklərə baxır, məlumatın düzgünlüyünü yoxlamır.
- Portal API-si dəyişərsə skriptə düzəliş lazım ola bilər.
- Serveri yükləməmək üçün `--delay` parametrini kiçik qoymayın.

## Töhfə vermək

Issue və pull request-lər xoş qarşılanır. Yeni yoxlama qaydası əlavə edərkən `tests/` qovluğuna uyğun test də yazın.

## Lisenziya

MIT
