# Biblical World Atlas

An interactive, offline-capable **2D Atlas**, **3D World Globe**, **3D Biblical Structures Studio**, and **Scripture Data Explorer** built on the complete OpenBible.info geocoding dataset and historical empire basemaps, styled in a TokyoNight-Sapphire dark theme.

## Quick Start

```bash
cd /home/linux/Project/biblical-world-atlas
./launch.sh
```

Or run directly with Python (zero external Python packages required):

```bash
python3 server.py --port 8090
```

Your browser will open automatically to `http://127.0.0.1:8090/`.

## Debian / Linux Mint `.deb` Package

Build the package:

```bash
./build-deb.sh
```

This creates `dist/biblical-world-atlas_1.0.0_all.deb`.

Install / remove:

```bash
sudo apt install ./dist/biblical-world-atlas_1.0.0_all.deb
biblical-world-atlas          # launch (reuses existing server if already running)
biblical-world-atlas --stop   # stop background server
sudo apt remove biblical-world-atlas
```

The package also installs a desktop menu entry (**Biblical World Atlas** under Education/Geography) with a right-click action to stop the background server.

## What's Included

### 1. Interactive 2D Atlas (`1`)
- **1,335 geocoded biblical places** (settlements, structures, gates, altars, rivers, seas, mountains, regions, valleys, Exodus campsites, people groups, ancient roads)
- **1,501 real GeoJSON geometries** (rivers, seas, valleys, mountain ranges, regions)
- **9 Historical Empire Overlays** (2000 BC Patriarchs → 100 AD Apostolic Age) via bottom timeline bar
- **Twelve Tribes of Israel** overlay (Joshua 13–21)
- **9 Curated Biblical Journeys** with numbered stops and step-by-step playback:
  - Abraham's Journey to Canaan, The Exodus & Mount Sinai, Joshua's Conquest, Babylonian Exile & Return, Life & Ministry of Jesus, Paul's 1st/2nd/3rd Missionary Journeys, Paul's Voyage to Rome
- **Offline-first basemap** (`Natural Earth` dark vector) plus optional online CartoDB Dark, Esri Satellite, and OpenTopoMap layers
- **Live filters** by category, testament (OT/NT/Both), Bible book (61 indexed books), and minimum verse count

### 2. Interactive 3D World Globe (`2`)
- Three.js 3D globe with relief elevation bump mapping and Fresnel atmospheric glow
- Texture switcher: **Dark Sapphire**, **Blue Marble Relief**, **Night Lights**
- Instanced 3D location pillars scaled by verse count and colored by category (click any pillar to inspect)
- Animated 3D curved great-circle journey arcs with traveling pulses
- 3D historical empire border overlays

### 3. 3D Biblical Structures Studio (`3`)
Nine procedurally constructed interactive 3D architectural models built from biblical proportions, with **Cutaway / Interior Reveal**, **Scripture Hotspot Pins**, **Lighting Moods** (*Golden Hour*, *Sacred Dawn*, *High Noon*, *Sanctuary Night*), **Camera Presets**, and a **Cubits / Meters / Feet** unit converter:
1. **Solomon's Temple** (`1 Kgs 6–7; 2 Chr 3–4`)
2. **The Tabernacle** (`Exod 25–27; 36–40`)
3. **Noah's Ark** (`Gen 6:14–16`)
4. **Herod's Second Temple Mount Complex** (`John 2:20; Mark 13:1–2`)
5. **Tower of Babel** (`Gen 11:1–9`)
6. **Ark of the Covenant & Mercy Seat** (`Exod 25:10–22`)
7. **Ezekiel's Visionary Temple** (`Ezek 40–42; 47`)
8. **The New Jerusalem** (`Rev 21:10–27; 22:1–2`)
9. **Golden Lampstand (Menorah)** (`Exod 25:31–40`)

### 4. Scripture Data Explorer (`4`)
- Browse, search, and sort all **1,342 biblical places** (including unlocated/special places), **55 biblical structure/gate/altar sites**, and **442 scholarly sources**
- One-click **Export CSV** and **Export JSON**

## Keyboard Shortcuts
- `1` — 2D Atlas
- `2` — 3D Globe
- `3` — 3D Structures Studio
- `4` — Data Explorer
- `/` — Focus global search
- `Esc` — Close detail drawer / search dropdown

## Data Attribution & Licenses
- **Bible Geocoding Data** by [OpenBible.info](https://www.openbible.info/geo/) (`CC BY 4.0`, with selected geometry from OpenStreetMap `ODbL 1.0`).
- **Historical Basemaps** by André Ourednik ([`historical-basemaps`](https://github.com/aourednik/historical-basemaps), `GPL-3.0`).
- **World Coastlines & Earth Textures** via Natural Earth / `world-atlas` and `three-globe` sample textures.
- **Vendored Libraries**: Leaflet 1.9.4, Three.js 0.160.0 + OrbitControls, TopoJSON Client 3.1.0 (bundled locally in `vendor/`).

## Rebuilding Data
To re-run the ETL pipeline from the cached `raw_data/` folder:
```bash
python3 scripts/build_data.py
```
