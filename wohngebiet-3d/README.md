# Wohngebiet in 3D

Ein three.js-Modell unseres Wohngebiets am Südostrand von Bad Saulgau, im Browser.

## Ansehen

`index.html` lädt `data.json` und die Luftbilder per `fetch`, darum braucht die Seite einen kleinen Webserver:

```
cd wohngebiet-3d
python3 -m http.server 8000
# dann http://localhost:8000/ öffnen
```

## Fahrmodus (Skateboard)

Der Knopf „Losfahren mit dem Skateboard“ im Panel lädt `fahren.js` nach und stellt dich auf die Straße vor eurem Haus. Arcade-Steuerung:

- Handy: linker Daumen ist ein Stick (vorn anschubsen, hinten bremsen, links/rechts lenken). Rechts tippen springt (Ollie). Der Trick-Knopf macht einen Kickflip, mit Stick links einen Heelflip, mit Stick hinten einen Shove-it.
- Computer: Pfeiltasten oder WASD, Leertaste springt, F macht einen Trick, R stellt neu auf, Esc beendet. Ein Gamepad geht auch.
- In der Luft lenken dreht dich: 180 und 360 geben Extrapunkte. Wer rückwärts landet, dreht automatisch zurück (Revert).
- Du fährst auf der gebauten Straßenoberfläche (`strassen.js`). Asphalt rollt am besten, Pflaster, Rinnen und Schotter zäher, Wiesen und Felder bremsen stark. Abseits der Straßen kommt der Untergrund aus der Farbe des Luftbilds.
- Hochborde (12 cm) halten die Rollen auf: hoch kommst du nur mit einem Sprung, zu schnell dagegen stürzt du. Abgesenkte Borde an Einfahrten (3 cm) und flache Borde im Neubaugebiet rollst du einfach hoch.
- Wände, Baumstämme, Laternen, Schilderpfosten, Leitpfosten und Carport-Pfosten sind Hindernisse. Wer zu schnell dagegen fährt, stürzt.

Aufbau, damit später ein Auto dazukommen kann:

| Datei | Inhalt |
| --- | --- |
| `fahren.js` | Was alle Fahrzeuge teilen: Steuerung (Touch, Tastatur, Gamepad), Kollisionen, Untergrund, Verfolgerkamera, Punkte, Töne |
| `skateboard.js` | Fahrer und Brett, Arcade-Physik, Tricks. Die Schnittstelle eines Fahrzeugs steht oben in der Datei |
| `index.html` | sammelt beim Bauen der Szene Wände, Stämme, Büsche und Pfosten und reicht sie als `world` an `fahren.js` |
| `strassen.js` | die Straßen als 3D-Flächen; liefert dem Spiel `heightAt(x, z)` (Höhe der Oberfläche) und `kindAt(x, z)` (Belag) |

Ein neues Fahrzeug ist ein weiteres Modul mit derselben Schnittstelle, eingetragen in `VEHICLES` in `fahren.js`.

## Straßen

Gebaut wie Straßen in Baden-Württemberg gebaut werden (RASt 06, Regelquerschnitte der Kommunen, StVO), vermessen auf dem DOP20:

- `tools/streets.py` misst entlang jeder Straße alle 1 m ein Querprofil im Luftbild (0,2 m Auflösung): Breite der Asphaltfahrbahn, Rinne, Seitenstreifen, Helligkeit. Schatten und Markierungen werden überbrückt, nur sichere Kanten zählen, dann wird entlang der Straße geglättet. Außerhalb des Luftbilds gelten Regelmaße je Straßenklasse.
- Daraus entstehen Flächen: Fahrbahn mit ausgerundeten Einmündungen, Pflasterrinne, Bord, Gehweg oder Pflasterstreifen, Fuß- und Radwege, Feldwege aus Schotter. Hochbord 12 cm an Gehwegen, an Einfahrten abgesenkt auf 3 cm; im Neubaugebiet (Mischverkehrsfläche) liegen Rinne und Streifen höhengleich.
- Ausstattung: Schachtdeckel (im Neubaugebiet paarweise, Schmutz- und Regenwasserkanal), Straßenabläufe in der Rinne, Straßenlaternen, Straßennamensschilder (Zeichen 437), Zone 30 (274.1), Vorfahrt achten (205) mit Wartelinie, Sackgasse (357), Leitpfosten außerorts.
- Markierungen nur, wo sie hingehören: Leitlinien auf den Hauptstraßen (innerorts 3 m Strich, 6 m Lücke, außerorts 6/12), Randlinien außerorts. In Tempo-30-Zonen gibt es keine Leitlinien, es gilt rechts vor links.
- Im Browser (`strassen.js`) werden die Flächen trianguliert, aufs Gelände gelegt und bekommen prozedurale Beläge: Asphalt mit Körnung, Flickstellen und vergossenen Rissen, Betonpflaster 20/10 im Läuferverband, Rinnensteine, Bordsteine mit Fugen. Unter den Straßen blendet eine Maske das Gelände aus.

## Was drin ist

| Teil | Quelle | Werkzeug |
| --- | --- | --- |
| Gebäude (Grundriss, Dachflächen, Höhen) | LGL-BW 3D-Gebäudemodelle LoD2, Kacheln 535/5316 und 537/5316 | `tools/lod2_import.py` |
| Neuere Häuser, Straßen, Flächen, Gewässer | Overture Maps (enthält OpenStreetMap) | `tools/fetch_overture.py` |
| Boden- und Dachtexturen, Dachfarben, Bäume | LGL-BW DOP20 vom 25.06.2025, Kachel 537/5316 | `tools/dop_ortho.py` |
| Gelände | LGL-BW DGM1 (1-m-Raster, Befliegung 01/2020), Kacheln 535/5316, 535/5318, 537/5316, 537/5318; außerhalb Terrain Tiles (AWS, u. a. SRTM), angeglichen | `tools/dgm_import.py`, `tools/build_data.py` |
| Baumhöhen, Aussortieren falscher Bäume | LGL-BW DOM1 minus DGM1, gleiche Kacheln | `tools/dgm_import.py`, `tools/build_data.py` |
| Straßenquerschnitte, Borde, Rinnen, Ausstattung | LGL-BW DOP20 (vermessen), Overture/OSM-Straßenachsen, Regelquerschnitte | `tools/streets.py` |
| Fassadenfarben, Dächer neuer Häuser | eigene Drohnenfotos | `tools/photo_overrides.py` |
| Unser Haus (mit Garage) | eigene Drohnenfotos, Maße aus LoD2 | von Hand in `index.html` |

Lizenzen: LGL-BW unter Datenlizenz Deutschland – Namensnennung 2.0; OpenStreetMap unter ODbL. Die Nachweise stehen auf der Seite unter „Datenquellen und Hinweise“.

## Daten neu bauen

Die Rohdaten liegen nicht im Repository: die Overture-GeoJSONs, die Terrain-Kacheln und die LGL-Zips (LoD2, DOP20, DGM1, DOM1). In einem eigenen Arbeitsordner:

```
cp wohngebiet-3d/tools/*.py arbeit/ && cd arbeit
for t in buildings segments water land_use land_cover infrastructure; do python3 fetch_overture.py $t; done
python3 lod2_import.py lod2.json LoD2_32_535_5316_2_bw.zip LoD2_32_537_5316_2_bw.zip
python3 dop_ortho.py <Ordner mit den entpackten dop20rgb_32_*.tif> lod2.json
python3 dgm_import.py dgm1.npz dgm1_32_*_bw.zip
python3 dgm_import.py dom1.npz dom1_32_*_bw.zip
python3 build_data.py
python3 streets.py <Ordner mit den entpackten dop20rgb_32_*.tif>
cp data.json ortho_near.jpg ortho_far.jpg ../wohngebiet-3d/
```

Danach in `index.html` die Konstante `EXPECT` auf die neue Größe von `data.json` setzen, in Bytes. Sie steuert nur den Ladebalken.

Benötigt werden Python 3 mit numpy, scipy, shapely 2, pyproj, lxml, Pillow, requests und pyarrow.

## Koordinaten

- Lokales System in Metern um 48.00198 N / 9.50019 E (`LAT0`/`LON0`): x nach Osten, z nach Süden (three.js), y nach oben.
- Höhen: y = Höhe über NN (DHHN2016) − 610,9 (`meta.baseElev`).
- Gelände: im Kern (±850 m) 5-m-Raster, außen 50 m und 200 m. Wo das DGM1 liegt, gilt es; am Rand blendet ein 150-m-Streifen auf SRTM über.
- Die LoD2-Gebäude stehen auf dem Modellgelände. Ihre Höhen werden relativ zum LoD2-Bodenpunkt übernommen (Abweichung Gelände zu LoD2-Boden im Median 4 cm).
- Unser Haus: Punkt (−25.0, −11.95) im Haupthaus, Garage (−26.15, −20.15), siehe `HOME_PTS` in `index.html` und `build_data.py`.
- LoD2-IDs: Haupthaus `DEBW_001000tFzRv` (Walmdach mit Zwerchgiebel, Traufe 6,9 m, First 9,8 m), Garage `DEBW_001000tFzRu`.

## Offen / nächste Schritte

- Fotorealistisches Modell von unserem Haus und den zwei Nachbarhäusern (liegt lokal unter `http://192.168.178.94:8080/haus/`) einbauen:
  1. Die Modelldatei (GLB oder Splat) nach `wohngebiet-3d/` kopieren.
  2. Ausrichtung, Maßstab und Lage an den LoD2-Grundrissen und Dächern der drei Häuser abgleichen.
  3. Dort die Häuser aus LoD2 und das handgebaute Haus ausblenden.
- Solaranlage auf der Ostseite unseres Dachs? Im Luftbild 2025 sind dunkle Module zu sehen, noch nicht bestätigt.
- Weitere LGL-Daten: DOP20 für Kachel 535/5316 (Luftbild auch im Westen).
- Fahrspiel, nächste Stufen: Auto als zweiter Modus, Spielziele (z. B. Strecken, Sammelpunkte), Grinds an Bordsteinen.
- Straßen: Für Straßen außerhalb des Luftbilds (Westen) fehlen gemessene Breiten; mit DOP20 535/5316 würden auch sie vermessen.
