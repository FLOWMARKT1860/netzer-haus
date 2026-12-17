# Wohngebiet in 3D

Ein three.js-Modell unseres Wohngebiets am Südostrand von Bad Saulgau, im Browser.

## Ansehen

`index.html` lädt `data.json` und die Luftbilder per `fetch`, darum braucht die Seite einen kleinen Webserver:

```
cd wohngebiet-3d
python3 -m http.server 8000
# dann http://localhost:8000/ öffnen
```

## Was drin ist

| Teil | Quelle | Werkzeug |
| --- | --- | --- |
| Gebäude (Grundriss, Dachflächen, Höhen) | LGL-BW 3D-Gebäudemodelle LoD2, Kacheln 535/5316 und 537/5316 | `tools/lod2_import.py` |
| Neuere Häuser, Straßen, Flächen, Gewässer | Overture Maps (enthält OpenStreetMap) | `tools/fetch_overture.py` |
| Boden- und Dachtexturen, Dachfarben, Bäume | LGL-BW DOP20 vom 25.06.2025, Kachel 537/5316 | `tools/dop_ortho.py` |
| Gelände | Terrain Tiles (AWS, u. a. SRTM) | in `tools/build_data.py` |
| Fassadenfarben, Dächer neuer Häuser | eigene Drohnenfotos | `tools/photo_overrides.py` |
| Unser Haus (mit Garage) | eigene Drohnenfotos, Maße aus LoD2 | von Hand in `index.html` |

Lizenzen: LGL-BW unter Datenlizenz Deutschland – Namensnennung 2.0; OpenStreetMap unter ODbL. Die Nachweise stehen auf der Seite unter „Datenquellen und Hinweise“.

## Daten neu bauen

Die Rohdaten liegen nicht im Repository: die Overture-GeoJSONs, die Terrain-Kacheln und die LGL-Zips. In einem eigenen Arbeitsordner:

```
cp wohngebiet-3d/tools/*.py arbeit/ && cd arbeit
for t in buildings segments water land_use land_cover infrastructure; do python3 fetch_overture.py $t; done
python3 lod2_import.py lod2.json LoD2_32_535_5316_2_bw.zip LoD2_32_537_5316_2_bw.zip
python3 dop_ortho.py <Ordner mit den entpackten dop20rgb_32_*.tif> lod2.json
python3 build_data.py
cp data.json ortho_near.jpg ortho_far.jpg ../wohngebiet-3d/
```

Danach in `index.html` die Konstante `EXPECT` auf die neue Größe von `data.json` setzen, in Bytes. Sie steuert nur den Ladebalken.

Benötigt werden Python 3 mit numpy, scipy, shapely 2, pyproj, lxml, Pillow, requests und pyarrow.

## Koordinaten

- Lokales System in Metern um 48.00198 N / 9.50019 E (`LAT0`/`LON0`): x nach Osten, z nach Süden (three.js), y nach oben.
- Höhen: y = Höhe über NN − 606,9 (`meta.baseElev`).
- Die LoD2-Gebäude stehen auf dem Modellgelände. Ihre Höhen werden relativ zum LoD2-Bodenpunkt übernommen.
- Unser Haus: Punkt (−25.0, −11.95) im Haupthaus, Garage (−26.15, −20.15), siehe `HOME_PTS` in `index.html` und `build_data.py`.
- LoD2-IDs: Haupthaus `DEBW_001000tFzRv` (Walmdach mit Zwerchgiebel, Traufe 6,9 m, First 9,8 m), Garage `DEBW_001000tFzRu`.

## Offen / nächste Schritte

- Fotorealistisches Modell von unserem Haus und den zwei Nachbarhäusern (liegt lokal unter `http://192.168.178.94:8080/haus/`) einbauen:
  1. Die Modelldatei (GLB oder Splat) nach `wohngebiet-3d/` kopieren.
  2. Ausrichtung, Maßstab und Lage an den LoD2-Grundrissen und Dächern der drei Häuser abgleichen.
  3. Dort die Häuser aus LoD2 und das handgebaute Haus ausblenden.
- Solaranlage auf der Ostseite unseres Dachs? Im Luftbild 2025 sind dunkle Module zu sehen, noch nicht bestätigt.
- Weitere LGL-Daten:
  - DGM1 (genaues Gelände)
  - DOM1 (Baumhöhen)
  - DOP20 für Kachel 535/5316 (Luftbild auch im Westen)
