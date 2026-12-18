# CLAUDE.md

Guidance for Claude Code when working in this repository. `AGENTS.md` is the same text; keep them identical apart from this header.

## What this is

Magnitude sensitivity: a deterministic magnitude-sensitivity map tool and a probabilistic seismic array-design tool. One Python package (`src/magnitude_sensitivity`, FastAPI) serves a JSON API and its own web pages (`web/`, TypeScript + Vite, built into `src/magnitude_sensitivity/static/`). It runs standalone and inside the TexNet Software Tools Portal, which proxies to it under `/embedded/magsens/`.

## Rules

- **The science must not change by accident.** `tests/test_baseline.py` compares 47 cases with the exact output of the original scripts (commit `d22fcdd`). Run it after any change under `core/`, `deterministic/` or `array_design/`. Never loosen it to a tolerance and never re-record the golden file to make a failure go away. If a number is meant to change, say so to the user first.
- **Speed-ups must be bit-identical.** `tests/test_*_equiv.py` keep frozen copies of the original `isosurface_triangles`, `combined_mw` and `sample_stations` and compare bytes on random inputs. A faster version of anything else gets the same kind of test. Keep the same random-number calls in the same order (e.g. `sample_stations` draws `rng.random()` against a cumulative sum, which is what `rng.choice(p=...)` does).
- **Do not unify the two tools' differing behaviour** (projection, point-in-polygon, grid caps, rounding). See `docs/SCIENCE_NOTES.md`.
- **Keep the licence notice** ("Use or modification of this software must cite this repository…") in module docstrings. `LICENSE` requires it.
- **Relative URLs only in `web/`.** No `/api/...`, no CDN. The pages must work under a path prefix and under the portal's Content-Security-Policy (`script-src 'self'`, so no inline scripts or `onclick=` attributes).
- Logic that exists both in Python and in the page (`layoutBetter`, `pointInFocus`, `localWeight`) must stay in step; the page copies are in `web/src` with vitest tests.
- `static/` is build output but is committed. Rebuild it (`npm run build` in `web/`) whenever `web/` changes, and commit both.
- **Dependencies are locked.** `requirements.txt` (runtime) and `requirements-dev.txt` (adds tests) pin every package exactly; `pyproject.toml` pins the direct ones. Change a version in `pyproject.toml` first, then regenerate both files from a new, empty venv (see their headers), never from `magsens_venv`, and run the full test suite including the baseline.
- Work goes on the `portal-app` branch.

## Commands

Python environment: `magsens_venv/` (Python 3.14, not committed). Use `pip --no-cache-dir`.

```
magsens_venv\Scripts\python -m pip install --no-cache-dir -r requirements-dev.txt
magsens_venv\Scripts\python -m pip install --no-cache-dir --no-deps -e .
magsens_venv\Scripts\python -m pytest                       # all tests
magsens_venv\Scripts\python -m pytest tests/test_baseline.py -k square_3d
magsens_venv\Scripts\python -m magnitude_sensitivity --no-browser --port 8799
cd web && npm install && npm test && npm run build
```

## Layout

- `core/physics.py` — `mo_prefactor`, `combined_mw`. `core/isosurface.py` — `isosurface_triangles`.
- `deterministic/service.py` — `compute_case` (the calculation), `run_case`, `update_view`, `figure_png` (storage and drawing), `shapefile_layer`, `CaseStore` (per-run folders under the data dir). `update_view` rewrites `stations.csv` by swapping in a complete file.
- `deterministic/layers.py` — what is drawn on the map but never changes a number: Ml conversion (`mw_to_ml`; maps are in Ml, the table/stats/3D in Mw), catalog events, shapefile layers, contours, station labels, the figure's parameter table. For 3D runs `scene_layers` sends the events (with depth) and layers to the viewer. Kept per run in `display.json` (not in `case.json`/`case.npz`, which the baseline compares). Shapefile layers live in the browser (`web/src/deterministic/layers.ts`), never on the server.
- `deterministic/texnet.py` — "Import events from TexNet Catalog": fetches the TexNet catalog's DownloadCsv API (the portal's import uses the same one; `MAGSENS_TEXNET_CATALOG_URL` overrides it) and returns the trimmed CSV, which the page then sends like an uploaded catalog. The server needs outbound HTTPS for it; tests replace the download.
- `array_design/` — `design.run_design`, `sensitivity.run_sensitivity`, `optimizer.start_optimize` (background job, polled; at most `MAX_RUNNING` = 2 at once), `volume.run_volume`, `shapefile.read_uploaded_shapefile`.
- `api/app.py` — `create_app(data_dir, secret=None, docs=None)`. Every route is here. A `ValueError` from a service is an input error: HTTP 400 `{"ok": false, "error": "..."}`. Any other exception is a 500 with a generic message (traceback in the server log), so raise `ValueError` for anything the user can fix. `/docs` and `/openapi.json` are served only when the tool runs on its own (no secret).
- `api/models.py` — one pydantic model per POST route. Strict types, no conversion: the services must receive exactly what was sent (`tests/test_api_models.py` runs the golden cases through the models). A new request field goes into its model; unlisted fields still pass through (`extra="allow"`). Grids are checked by row only, for speed.
- `__main__.py` — command line. `--hosted` requires `MAGSENS_SECRET` and the `X-MagSens-Secret` header on every request.
- `tests/baseline/cases.py` — the regression cases; `capture_baseline.py` re-runs them against the original scripts read from git.
