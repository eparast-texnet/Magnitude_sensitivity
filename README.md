# Magnitude sensitivity

Deterministic magnitude-sensitivity maps and probabilistic seismic array design, in the browser.

The repository is private until the accompanying manuscript is published.

## Run it on your computer

Needs Python 3.12 or newer. One-time setup, from this folder:

```
py -3.14 -m venv magsens_venv
magsens_venv\Scripts\python -m pip install --no-cache-dir -r requirements.txt
magsens_venv\Scripts\python -m pip install --no-cache-dir --no-deps -e .
```

`requirements.txt` pins every package, including indirect ones, to the exact versions that were
tested. `--no-deps` then adds only this package, so pip cannot pick different versions.

Then start it:

```
magsens_venv\Scripts\python -m magnitude_sensitivity
```

or double-click `run_standalone.bat`. A browser page opens at `http://127.0.0.1:8765/`
(the next free port is used when 8765 is taken). Leave the window running; Ctrl+C stops it.

| Option | Meaning |
|---|---|
| `--port N` | Listen on port N. |
| `--data-dir DIR` | Where stored runs go. Default: `magnitude_sensitivity` in the temporary folder. Runs older than a day are removed. |
| `--no-browser` | Do not open a browser page. |
| `--hosted`, `--parent-pid N` | Used by the Software Tools Portal; see below. |

Background maps and the Leaflet map tiles need an internet connection. Everything else works offline.

### 3D view

The 3D isosurface view uses [deck.gl](https://deck.gl) (MIT licence) and needs a browser with
WebGL 2 (any current Chrome, Edge, Firefox or Safari). It is downloaded only when a 3D view is
first shown.

- Runs with a geographic area (latitude/longitude or shapefile in the deterministic tool, Map mode
  in array design) open on a tilted map with a basemap at the surface. **Orbit** switches to a
  free rotation, from the side or from below. Runs without geography (square mode, XY mode) open
  in Orbit only.
- Depth is stretched so it reads against the map (**Depth ×**, set automatically to about a third
  of the width); the depth labels always show true kilometres.
- Every preset Mw level inside the run's range is drawn as a nested, see-through surface; the
  selected level is opaque. Picking another level in the list switches without a new calculation
  when that level is already drawn.
- Hovering a station shows its name (and, in the deterministic tool, its Mw at the viewed depth).
- **Download** saves a PNG at 1200 dpi, or the largest the graphics card can draw (the file name
  says which), with the legend, scale bar, north arrow and map credit.

Basemaps (choose in **Map**): USGS National Map Topo and Imagery (US public domain; the
default), OpenStreetMap ("© OpenStreetMap contributors") and Esri World Imagery ("Tiles © Esri").
The credit for the chosen map is always shown and exported. Tiles are loaded as images from
`basemap.nationalmap.gov`, `*.tile.openstreetmap.org` and `server.arcgisonline.com`; without an
internet connection the 3D view still works, without the map.

## Inside the Software Tools Portal

The portal starts the same program with `--hosted` and shows its pages inside a portal page.
In that mode every request must carry the secret from the `MAGSENS_SECRET` environment variable
in an `X-MagSens-Secret` header, so only the portal can reach it, and `--parent-pid` makes it
stop when the portal stops. The pages use relative addresses only, so they work at
`/embedded/magsens/` exactly as they do at `/`.

On the server, use a machine-wide Python 3.14 install and create the environment in this folder
with the three commands under "Run it on your computer". Then check it:

```
magsens_venv\Scripts\python -m pip check
magsens_venv\Scripts\python -m magnitude_sensitivity --no-browser --port 8799
```

`pip check` must report no broken requirements. The second command should start the server;
stop it with Ctrl+C. The portal's `EmbeddedApps:magsens` setting points at
`magsens_venv\Scripts\python.exe` in this folder.

## Layout

```
src/magnitude_sensitivity/
  core/            Closed-form magnitude (Mo/R^3, combined Mw) and the isosurface. One copy, used by both tools.
  deterministic/   Station tables, UTM, shapefile outlines, grid, matplotlib figure (in Ml, with optional
                   contours, catalog events and shapefile layers), stored runs.
  array_design/    Design sampling, masks, scenario sensitivity, optimizer, 3D volume.
  api/             FastAPI application: JSON API under /api, built pages under /.
  static/          Built web pages (generated from web/, committed so Python alone is enough to run).
web/               Page source: TypeScript + Vite.
tests/             pytest. tests/baseline holds the golden numerical baseline.
docs/SCIENCE_NOTES.md   What the two tools calculate differently, and why that was kept.
```

## Development

```
magsens_venv\Scripts\python -m pip install --no-cache-dir -r requirements-dev.txt
magsens_venv\Scripts\python -m pip install --no-cache-dir --no-deps -e .
magsens_venv\Scripts\python -m pytest
```

Dependency versions are pinned twice: the direct ones in `pyproject.toml`, and every package in
`requirements.txt` (runtime) and `requirements-dev.txt` (adds pytest and httpx). To change a
version, change it in `pyproject.toml`. Then regenerate both requirements files from a new, empty
venv as their header comments describe, and run the full test suite.

`tests/test_baseline.py` runs 47 cases and requires the exact numbers the original scripts
produced (commit `d22fcdd`). A change that alters any number fails there. If a number is meant
to change, say so in the commit and re-record the baseline deliberately; see
`tests/baseline/capture_baseline.py`.

Pages:

```
cd web
npm install
npm test
npm run build     # writes src/magnitude_sensitivity/static
```

## Citation

Anyone who uses this software, or who changes it, must cite this repository:

eparast-texnet (2026). Magnitude sensitivity. https://github.com/eparast-texnet/Magnitude_sensitivity

See `LICENSE` and `CITATION.cff`. When the manuscript is published, cite that paper as well.
