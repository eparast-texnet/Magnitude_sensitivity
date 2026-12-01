# Magnitude sensitivity

Deterministic magnitude-sensitivity maps and probabilistic seismic array design, in the browser.

The repository is private until the accompanying manuscript is published.

## Run it on your computer

Needs Python 3.12 or newer. One-time setup, from this folder:

```
py -3.14 -m venv magsens_venv
magsens_venv\Scripts\python -m pip install --no-cache-dir -e .
```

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

## Inside the Software Tools Portal

The portal starts the same program with `--hosted` and shows its pages inside a portal page.
In that mode every request must carry the secret from the `MAGSENS_SECRET` environment variable
in an `X-MagSens-Secret` header, so only the portal can reach it, and `--parent-pid` makes it
stop when the portal stops. The pages use relative addresses only, so they work at
`/embedded/magsens/` exactly as they do at `/`.

## Layout

```
src/magnitude_sensitivity/
  core/            Closed-form magnitude (Mo/R^3, combined Mw) and the isosurface. One copy, used by both tools.
  deterministic/   Station tables, UTM, shapefile outlines, grid, matplotlib figure, stored runs.
  array_design/    Design sampling, masks, scenario sensitivity, optimizer, 3D volume.
  api/             FastAPI application: JSON API under /api, built pages under /.
  static/          Built web pages (generated from web/, committed so Python alone is enough to run).
web/               Page source: TypeScript + Vite.
tests/             pytest. tests/baseline holds the golden numerical baseline.
docs/SCIENCE_NOTES.md   What the two tools calculate differently, and why that was kept.
```

## Development

```
magsens_venv\Scripts\python -m pip install --no-cache-dir -e .[dev]
magsens_venv\Scripts\python -m pytest
```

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
