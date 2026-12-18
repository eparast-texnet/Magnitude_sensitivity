# Science notes

The package was built from two separate programs: the deterministic page
(`magnitude sensitivity.py`) and the array-design page (`array_design_web.py`).
The calculation code was moved into modules without being rewritten, and
`tests/test_baseline.py` checks 47 cases against the numbers those programs
produced at commit `d22fcdd`.

## One copy

Both programs carried their own copy of these, and the copies gave bit-identical
results on the baseline cases. The package keeps one:

| Function | Module |
|---|---|
| `mo_prefactor` — closed-form Mo/R³ per station (Lambert W) | `core/physics.py` |
| `combined_mw` — Mw = (2/3)·log10(Mo) − 6.03 per station, max over each station's K nearest stations, min over stations | `core/physics.py` |
| `isosurface_triangles` | `core/isosurface.py` |

## Kept different on purpose

The two tools do the following differently. Making them agree would change
published-style numbers, so each tool keeps its own behaviour. These are for
the authors to reconcile.

| Topic | Deterministic | Array design |
|---|---|---|
| Lon/lat to metres | True UTM (pyproj, `utm` as fallback), zone chosen by the user | Local equirectangular: x = (lon − west)·111320·cos(lat₀), y = (lat − south)·111132 |
| Point in polygon | matplotlib `Path.contains_points` | Ray casting (`points_in_polygon`) |
| Shapefile ring closing | Closed when the gap ≤ 0.001 × span | Closed when the gap ≤ 0.002 × span |
| Shapefile outline detail | Full detail | Thinned to ≤ 700 points and rounded (6 decimals in degrees, 1 in metres) before it masks the grid |
| Grid size cap | 30,000 cells (8,000 in 3D) | 25,000 cells |
| Grid axis | `axis_nodes` | `axis_nodes` with an extra lower-bound filter; spacing floor of 0.001 m |
| Isosurface colour | matplotlib `jet` | `_jet_rgb`, a piecewise-linear approximation |
| 3D depths | From the user’s z range and step, at most 10 levels plus the plan depth | Fixed: 0 to 10 km every 1 km |
| Output rounding | Full precision | Median, max, ratio and grid values rounded to 3 decimals |
| Input names | `Vp, Vs, Q, k_stress, delta_sigma, K, u_dot` | `vp, vs, q, k, stress, k_sta, u` |

Within the array-design tool:

- The optimizer scores trial layouts on a thinned grid (≤ 2,000 cells) and only the final
  layout on the full grid.
- The server picks the best scenario with a plain minimum of (max Mw, median Mw). The page
  re-ranks with a 1e-4 tolerance (`layoutBetter`). Near-ties can therefore disagree.
- `Median/Max` is blank when |max| < 0.05.

## Changed deliberately

These do not alter any calculated number.

- **Shapefile sidecar files.** The deterministic program used to look in its own folder and the
  working directory for `.shx/.dbf/.prj` files that were missing from an upload. On a shared
  server that could read another person's files, so only uploaded files are used now. A projected
  shapefile uploaded without its `.prj` is rejected with the same message as before.
- **Optimizer seed.** The optimizer can take a seed so it can be tested. The pages do not send
  one, so a run is still different each time, as before.
- **Optimizer job ids** are random strings instead of 1, 2, 3, because several people may share
  one server.
- **Stored runs** older than a day are removed.

## Added after the original scripts (deterministic map)

From the upstream commit `88b8302` ("Show maps in local magnitude…"), carried over in
behaviour, not line by line. None of it changes a calculated number: `compute_case` is
untouched, and the stats, station table and log (apart from extra notes) stay the same.

- **Maps in local magnitude.** The plan view, its sections and the contour lines show
  Ml = (Mw − 0.09) / 0.91 (`layers.mw_to_ml`). The colour min/max are still entered as Mw and
  converted. The station table, the stats line, the log and the 3D isosurfaces stay in Mw.
- **Contour lines** (optional) every 0.2 Ml, labelled, on the plan view and the sections.
- **Catalog events** (optional CSV) as circles on the Ml colour scale, sized by magnitude.
  Differences from upstream: the TexNet column names `Local Magnitude` / `local_magnitude` and
  `Latitude (WGS84)` are recognised (upstream only matched `magnitude`, `mag`, `ml`, `mw`);
  the magnitude type is chosen (auto from the column name, Ml or Mw) instead of always treating
  the catalog as Mw and converting it; events outside the map are left out so a large catalog
  does not zoom the map out.
- **Station labels** can be turned off, on the plan view and in the 3D view.
- **Noise frequency band** (Hz) is recorded with the run and shown, with Vp, Vs, Q, stress
  drop, density and the mean station noise, in a table on the 1200 dpi figure only. Upstream
  made the band a required input; here it is optional (blank shows a dash).
- **3D view** (not upstream): catalog events at their hypocentre depth (a depth column in km; for
  TexNet, the depth relative to the ground surface is preferred over the one relative to sea level;
  no depth: drawn at the surface), coloured on the same Ml scale, and the shapefile layers at the
  surface. Both can be switched off in the 3D legend and are in the 3D figure download.
- **Import events from TexNet Catalog** (not upstream): the server fetches the public TexNet
  catalog (minimum magnitude, optional UTC dates) and keeps its event, magnitude, location and
  ground-surface depth columns; it is then read exactly like an uploaded catalog.
- **Shapefile layers** drawn on top of the map with a legend. Upstream kept one project file on
  the server shared by everyone; here the page keeps the layers in the browser (and in a saved
  JSON file in the same `{"version": 1, "layers": [...]}` form), and sends the ticked ones with
  each run or view, so users of the hosted tool never see each other's layers.

## Open questions for the authors

- The code cites no paper for the closed form, the constant 6.03, or k = 0.32.
- `target_mw` on the array-design page is disabled and unused.
