"""Numerical regression cases shared by the baseline capture and the tests.

`build_cases(adapter)` runs every case through an adapter and returns
{case name: JSON-serialisable result}. The capture script runs it against the
original scripts (commit d22fcdd); the tests run it against the package and
require identical output.
"""

from __future__ import annotations

import base64
import struct

import numpy as np

EXAMPLE_CSV = """station,easting,northing
S1,4000,5000
S2,12000,5000
S3,4000,12000
S4,12000,12000
S5,8000,8000
"""

LATLON_CSV = """Station Code,Latitude,Longitude,noise (m/s),bad noise
PB01,31.60,-102.40,2e-8,1e-8
PB02,31.95,-102.10,5e-9,
PB03,31.70,-101.80,1e-8,-1
PB04,32.20,-102.30,3e-8,abc
PB05,32.05,-101.70,8e-9,4e-8
PB06,31.85,-102.05,1.5e-8,2e-8
PB07,33.50,-100.20,1e-8,1e-8
"""

DET_DEFAULTS = {
    "csv_text": EXAMPLE_CSV,
    "coord_mode": "auto",
    "aoi_mode": "square",
    "east_min": 0, "east_max": 20, "north_min": 0, "north_max": 20, "area_units": "km",
    "lon_min": -102, "lon_max": -100, "lat_min": 31, "lat_max": 33,
    "overlay_alpha": 0.55,
    "clip": True,
    "noise_mode": "constant",
    "u_dot": 1e-8,
    "noise_column": "",
    "Vp": 3000, "Vs": 1800, "rho": 2500, "Q": 140, "k_stress": 0.32, "delta_sigma": 1e6,
    "view_mode": "2d",
    "depth": 2000,
    "K": 5,
    "z_min": 0, "z_max": 10000, "dz": 2000,
    "iso_mw": 1,
    "cross_sections": True,
    "grid_spacing_m": 2000,
    "utm_zone": 13, "utm_letter": "R",
    "vmin": -0.5, "vmax": 4,
}

SENS_DEFAULTS = {
    "u": 1e-8, "vp": 3000, "vs": 1800, "rho": 2500, "q": 140, "k": 0.32, "stress": 1e6,
    "depth": 2000, "k_sta": 5,
}


def polygon_shp(rings):
    """Bytes of a minimal polygon .shp with one record holding the given rings."""
    points = [pt for ring in rings for pt in ring]
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    parts = []
    start = 0
    for ring in rings:
        parts.append(start)
        start += len(ring)
    body = struct.pack("<i", 5)
    body += struct.pack("<4d", min(xs), min(ys), max(xs), max(ys))
    body += struct.pack("<ii", len(parts), len(points))
    body += struct.pack("<" + "i" * len(parts), *parts)
    for x, y in points:
        body += struct.pack("<2d", x, y)
    record = struct.pack(">ii", 1, len(body) // 2) + body
    header = struct.pack(">i", 9994) + b"\x00" * 20
    header += struct.pack(">i", (100 + len(record)) // 2)
    header += struct.pack("<ii", 1000, 5)
    header += struct.pack("<8d", min(xs), min(ys), max(xs), max(ys), 0, 0, 0, 0)
    return header + record


WGS84_PRJ = (
    'GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
    'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]'
)
UTM13_PRJ = (
    'PROJCS["WGS_1984_UTM_Zone_13N",GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",'
    'SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],'
    'UNIT["Degree",0.0174532925199433]],PROJECTION["Transverse_Mercator"],'
    'PARAMETER["False_Easting",500000.0],PARAMETER["False_Northing",0.0],'
    'PARAMETER["Central_Meridian",-105.0],PARAMETER["Scale_Factor",0.9996],'
    'PARAMETER["Latitude_Of_Origin",0.0],UNIT["Meter",1.0]]'
)

LONLAT_RING = [
    (-102.5, 31.5), (-101.6, 31.45), (-101.5, 32.1), (-101.9, 32.35),
    (-102.45, 32.25), (-102.5, 31.5),
]
# Not quite closed: the gap is inside both tools' closing tolerance.
NEARLY_CLOSED_RING = LONLAT_RING[:-1] + [(-102.5003, 31.5002)]
UTM_RING = [
    (740000.0, 3490000.0), (800000.0, 3492000.0), (805000.0, 3560000.0),
    (760000.0, 3580000.0), (738000.0, 3555000.0), (740000.0, 3490000.0),
]


def _b64(data):
    return base64.b64encode(data).decode("ascii")


def _part(name, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return {"name": name, "b64": _b64(data)}


def _jsonable(value):
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, np.ndarray):
        if value.dtype.kind in "US":
            return [str(item) for item in value.tolist()]
        return _jsonable(value.tolist())
    if isinstance(value, np.generic):
        return value.item()
    return value


LATLON_BOX = {"lon_min": -102.6, "lon_max": -101.5, "lat_min": 31.4, "lat_max": 32.4}


def _det(overrides):
    payload = dict(DET_DEFAULTS)
    payload.update(overrides)
    return payload


def _physics_cases(adapter, out):
    u = np.array([1e-9, 5e-9, 1e-8, 3.3e-8, 1e-7, 2.5e-6])
    sweeps = [
        (2500, 3000, 1800, 140, 0.32, 1e6),
        (2700, 5500, 3200, 600, 0.21, 3e6),
        (2200, 2000, 900, 40, 0.37, 1e5),
        (2650, 4200, 2400, 250, 0.26, 1e7),
    ]
    rng = np.random.default_rng(20261201)
    stations = rng.uniform(0, 40000, size=(9, 2))
    x_axis = np.linspace(-5000, 45000, 41)
    y_axis = np.linspace(0, 40000, 33)
    noise = rng.uniform(5e-9, 5e-8, size=9)
    for name, prefactor_fn, combined_fn in (
        ("det", adapter.det_mo_prefactor, adapter.det_combined_mw),
        ("ad", adapter.ad_mo_prefactor, adapter.ad_combined_mw),
    ):
        out[f"physics/{name}/prefactor"] = [
            _jsonable(prefactor_fn(u, *sweep)) for sweep in sweeps
        ]
        prefactor = prefactor_fn(noise, *sweeps[0])
        out[f"physics/{name}/combined"] = {
            f"depth{depth}_k{k}": _jsonable(combined_fn(stations, depth, x_axis, y_axis, k, prefactor))
            for depth in (0, 1500, 8000)
            for k in (1, 3, 5, 20)
        }
    volume = np.stack([
        adapter.det_combined_mw(stations, depth, x_axis[::4], y_axis[::4], 4, prefactor)
        for depth in (0.0, 2000.0, 4000.0, 6000.0)
    ])
    volume[1, 2, 3] = np.nan
    level = float(np.nanmedian(volume))
    for name, iso_fn in (("det", adapter.det_isosurface), ("ad", adapter.ad_isosurface)):
        triangles = iso_fn(volume, level, x_axis[::4] / 1000.0, y_axis[::4] / 1000.0,
                           np.array([0.0, 2.0, 4.0, 6.0]))
        out[f"physics/{name}/isosurface"] = [[_jsonable(np.asarray(p)) for p in tri] for tri in triangles]


def _deterministic_cases(adapter, out):
    lonlat_parts = [_part("area.shp", polygon_shp([LONLAT_RING])), _part("area.prj", WGS84_PRJ)]
    cases = {
        "square_2d": {},
        "square_2d_k2_deep": {"K": 2, "depth": 5000, "grid_spacing_m": 500},
        "square_2d_miles_noclip": {
            "area_units": "miles", "east_min": 1, "east_max": 9, "north_min": 2, "north_max": 10,
            "clip": False, "grid_spacing_m": 750,
        },
        "square_2d_clip_subset": {"east_max": 10, "north_max": 10, "K": 1, "grid_spacing_m": 250},
        "square_2d_coarsened": {"grid_spacing_m": 50},
        "square_3d": {"view_mode": "3d", "iso_mw": 0.5},
        "square_3d_odd_depth": {
            "view_mode": "3d", "depth": 2500, "dz": 300, "z_max": 6000, "iso_mw": 1,
            "cross_sections": False, "grid_spacing_m": 1000,
        },
        "latlon_2d": {"csv_text": LATLON_CSV, "aoi_mode": "latlon", **LATLON_BOX, "grid_spacing_m": 4000},
        "latlon_2d_noise_column": {
            "csv_text": LATLON_CSV, "aoi_mode": "latlon", **LATLON_BOX, "noise_mode": "column",
            "noise_column": "noise (m/s)", "grid_spacing_m": 5000, "K": 3,
        },
        "latlon_2d_bad_noise_column": {
            "csv_text": LATLON_CSV, "aoi_mode": "latlon", **LATLON_BOX, "noise_mode": "column",
            "noise_column": "bad noise", "grid_spacing_m": 5000, "clip": False,
        },
        "latlon_3d": {
            "csv_text": LATLON_CSV, "aoi_mode": "latlon", **LATLON_BOX, "view_mode": "3d",
            "grid_spacing_m": 8000, "iso_mw": 1.5,
        },
        "utm_stations_latlon_area": {
            "csv_text": "name,x,y\nA,760000,3500000\nB,790000,3510000\nC,770000,3540000\nD,800000,3550000\n",
            "aoi_mode": "latlon", "lon_min": -102.4, "lon_max": -101.6, "lat_min": 31.4,
            "lat_max": 32.3, "grid_spacing_m": 3000, "K": 2,
        },
        "shapefile_2d": {
            "csv_text": LATLON_CSV, "aoi_mode": "shapefile", "shapefile": lonlat_parts,
            "grid_spacing_m": 3000,
        },
        "shapefile_3d": {
            "csv_text": LATLON_CSV, "aoi_mode": "shapefile", "shapefile": lonlat_parts,
            "view_mode": "3d", "grid_spacing_m": 6000, "iso_mw": 2,
        },
        "shapefile_nearly_closed_no_prj": {
            "csv_text": LATLON_CSV, "aoi_mode": "shapefile",
            "shapefile": [_part("b.shp", polygon_shp([NEARLY_CLOSED_RING]))],
            "grid_spacing_m": 5000,
        },
        "shapefile_projected": {
            "csv_text": LATLON_CSV, "aoi_mode": "shapefile",
            "shapefile": [_part("u.shp", polygon_shp([UTM_RING])), _part("u.prj", UTM13_PRJ)],
            "grid_spacing_m": 4000, "K": 2,
        },
    }
    for name, overrides in cases.items():
        payload = _det(overrides)
        run = adapter.det_run(payload)
        entry = {"run": run}
        if name in ("square_2d", "latlon_2d", "shapefile_2d"):
            entry["view_3000"] = adapter.det_view(run, {"depth": 3000})
        if name in ("square_3d", "latlon_3d", "shapefile_3d"):
            entry["view_iso"] = adapter.det_view(run, {"depth": 6000, "iso_mw": 2})
        out[f"deterministic/{name}"] = _jsonable(entry)
    out["deterministic/preview_example"] = _jsonable(adapter.det_preview(
        {"csv_text": EXAMPLE_CSV, "coord_mode": "auto", "utm_zone": 13, "utm_letter": "R"}))
    out["deterministic/preview_latlon"] = _jsonable(adapter.det_preview(
        {"csv_text": LATLON_CSV, "coord_mode": "auto", "utm_zone": 13, "utm_letter": "R"}))


def _array_design_cases(adapter, out):
    xy_payload = {
        "mode": "xy", "xmin": 0, "xmax": 100000, "ymin": 0, "ymax": 100000, "spacing": 2000,
        "weights": [
            {"x": 30000, "y": 60000, "sigma": 15000, "amplitude": 3},
            {"x": 70000, "y": 35000, "sigma": 10000, "amplitude": 1},
        ],
        "fixed": [], "brushes": [], "aoi": [],
        "n_new": 5, "min_distance": 4000, "n_iter": 12, "min_azimuth": 180, "seed": "7",
    }
    xy_masked = dict(xy_payload)
    xy_masked.update({
        "fixed": [[20000, 20000], [82000, 78000]],
        "brushes": [
            {"points": [[10000, 50000], [40000, 55000], [60000, 90000]], "radius": 6000},
            {"points": [[75000, 30000]], "radius": 9000},
        ],
        "aoi": [[[5000, 5000], [95000, 8000], [90000, 92000], [50000, 97000], [8000, 88000]]],
        "n_new": 4, "seed": "11", "n_iter": 9,
    })
    map_payload = {
        "mode": "map", "west": -103.2, "east": -101.0, "south": 31.0, "north": 32.8,
        "spacing": 3000,
        "weights": [
            {"lon": -102.2, "lat": 31.7, "sigma": 80000, "amplitude": 3},
            {"lon": -101.5, "lat": 32.4, "sigma": 30000, "amplitude": 1},
        ],
        "fixed": [[-102.6, 31.4], [-101.4, 32.5]],
        "brushes": [{"points": [[-102.9, 32.0], [-102.0, 32.1]], "radius": 12000}],
        "aoi": [[[-103.0, 31.1], [-101.1, 31.2], [-101.2, 32.7], [-102.9, 32.6]]],
        "n_new": 6, "min_distance": 8000, "n_iter": 8, "min_azimuth": 200, "seed": "3",
    }
    crowded = dict(xy_payload)
    crowded.update({"spacing": 10000, "n_new": 30, "min_distance": 30000, "n_iter": 3, "seed": "5"})
    uniform = dict(xy_payload)
    uniform.update({"weights": [], "spacing": 500, "n_iter": 4, "seed": "21"})

    designs = {}
    for name, payload in (
        ("xy", xy_payload), ("xy_masked", xy_masked), ("map", map_payload),
        ("xy_crowded", crowded), ("xy_uniform_coarsened", uniform),
    ):
        designs[name] = adapter.ad_run_design(payload)
        out[f"array_design/design/{name}"] = _jsonable(designs[name])

    def follow_up(design_name, extra):
        design = designs[design_name]
        payload = dict(SENS_DEFAULTS)
        payload.update({
            "x": design["x"], "y": design["y"], "weight": design["weight"],
            "area": design.get("area"),
        })
        payload.update(extra)
        return payload

    focus_xy = {"x": 45000, "y": 50000, "rx": 30000, "ry": 15000, "rotation": 25}
    out["array_design/sensitivity/xy"] = _jsonable(adapter.ad_run_sensitivity(
        follow_up("xy", {"designs": designs["xy"]["designs"]})))
    out["array_design/sensitivity/xy_focus_stats"] = _jsonable(adapter.ad_run_sensitivity(
        follow_up("xy", {"designs": designs["xy"]["designs"], "focus": focus_xy, "stats_only": True})))
    out["array_design/sensitivity/xy_masked_focus"] = _jsonable(adapter.ad_run_sensitivity(
        follow_up("xy_masked", {
            "designs": designs["xy_masked"]["designs"], "focus": focus_xy,
            "depth": 5000, "k_sta": 3, "u": 3e-8,
        })))
    out["array_design/sensitivity/map"] = _jsonable(adapter.ad_run_sensitivity(
        follow_up("map", {"designs": designs["map"]["designs"], "k_sta": 4})))
    out["array_design/sensitivity/uniform_thinned"] = _jsonable(adapter.ad_run_sensitivity(
        follow_up("xy_uniform_coarsened", {
            "designs": designs["xy_uniform_coarsened"]["designs"][:2],
        })))

    for name, design_name, extra in (
        ("xy", "xy", {}),
        ("xy_iso2", "xy", {"iso_mw": 2}),
        ("map", "map", {"mode": "map", "n_fixed": 2, "iso_mw": 2.5}),
        ("map_auto_iso", "map", {"mode": "map", "n_fixed": 2, "iso_mw": ""}),
    ):
        design = designs[design_name]
        best = design["designs"][design["best"]]
        out[f"array_design/volume/{name}"] = _jsonable(adapter.ad_run_volume(
            follow_up(design_name, dict({"stations": best["stations"]}, **extra))))

    best_xy = designs["xy"]["designs"][designs["xy"]["best"]]
    out["array_design/optimize/xy_one"] = _jsonable(adapter.ad_optimize(follow_up("xy", {
        "stations": best_xy["stations"], "n_fixed": 0, "move": [1],
        "iterations": 25, "min_distance": 4000, "radius": "",
    }), 101))
    out["array_design/optimize/xy_two_focus"] = _jsonable(adapter.ad_optimize(follow_up("xy", {
        "stations": best_xy["stations"], "n_fixed": 0, "move": [0, 3],
        "iterations": 30, "min_distance": 4000, "radius": 9000, "focus": focus_xy,
    }), 202))
    best_map = designs["map"]["designs"][designs["map"]["best"]]
    out["array_design/optimize/map"] = _jsonable(adapter.ad_optimize(follow_up("map", {
        "stations": best_map["stations"], "n_fixed": 2, "move": [4],
        "iterations": 20, "min_distance": 8000, "radius": 15000,
        "mode": "map", "west": -103.2, "south": 31.0, "north": 32.8,
    }), 303))
    masked_best = designs["xy_masked"]["designs"][designs["xy_masked"]["best"]]
    out["array_design/optimize/xy_masked"] = _jsonable(adapter.ad_optimize(follow_up("xy_masked", {
        "stations": masked_best["stations"], "n_fixed": 2, "move": [2, 5],
        "iterations": 30, "min_distance": 4000, "radius": 12000,
    }), 404))

    out["array_design/shapefile/lonlat"] = _jsonable(adapter.ad_shapefile(
        {"parts": [_part("a.shp", polygon_shp([LONLAT_RING])), _part("a.prj", WGS84_PRJ)]}))
    out["array_design/shapefile/nearly_closed"] = _jsonable(adapter.ad_shapefile(
        {"parts": [_part("a.shp", polygon_shp([NEARLY_CLOSED_RING]))]}))
    out["array_design/shapefile/projected"] = _jsonable(adapter.ad_shapefile(
        {"parts": [_part("u.shp", polygon_shp([UTM_RING])), _part("u.prj", UTM13_PRJ)]}))
    out["array_design/shapefile/metres_no_prj"] = _jsonable(adapter.ad_shapefile(
        {"parts": [_part("u.shp", polygon_shp([UTM_RING]))]}))
    dense = [
        (-102.0 + 0.5 * np.cos(t), 32.0 + 0.4 * np.sin(t))
        for t in np.linspace(0.0, 2.0 * np.pi, 1501)
    ]
    out["array_design/shapefile/thinned"] = _jsonable(adapter.ad_shapefile(
        {"parts": [_part("d.shp", polygon_shp([dense])), _part("d.prj", WGS84_PRJ)]}))


def build_cases(adapter):
    out = {}
    _physics_cases(adapter, out)
    _deterministic_cases(adapter, out)
    _array_design_cases(adapter, out)
    return out


def differences(expected, actual, path=""):
    """Paths where two JSON-like trees differ. NaN equals NaN; nothing else is tolerated."""
    if isinstance(expected, dict) and isinstance(actual, dict):
        found = []
        for key in sorted(set(expected) | set(actual)):
            if key not in expected or key not in actual:
                found.append(f"{path}/{key}: only on one side")
            else:
                found.extend(differences(expected[key], actual[key], f"{path}/{key}"))
        return found
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: length {len(expected)} != {len(actual)}"]
        found = []
        for index, (left, right) in enumerate(zip(expected, actual)):
            found.extend(differences(left, right, f"{path}[{index}]"))
            if len(found) > 20:
                break
        return found
    if isinstance(expected, float) and isinstance(actual, float):
        if expected != expected and actual != actual:
            return []
    if type(expected) is not type(actual) and not (
        isinstance(expected, (int, float)) and isinstance(actual, (int, float))
        and not isinstance(expected, bool) and not isinstance(actual, bool)
    ):
        return [f"{path}: {expected!r} != {actual!r}"]
    return [] if expected == actual else [f"{path}: {expected!r} != {actual!r}"]
