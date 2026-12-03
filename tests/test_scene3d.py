"""The 3D page's additions next to the mesh: lon/lat ("geo") and nested surfaces ("shells").

Neither may change the mesh the original scripts made; the golden cases pin the
mesh itself, these tests pin the additions.
"""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cases import DET_DEFAULTS, LATLON_BOX, LATLON_CSV, SENS_DEFAULTS
from magnitude_sensitivity.api.app import create_app
from magnitude_sensitivity.array_design.geometry import M_PER_DEG_LAT, metres_per_deg_lon
from magnitude_sensitivity.core.shells import MAX_SHELLS, shell_levels
from magnitude_sensitivity.deterministic.coords import latlon_to_utm

LATLON_3D = dict(
    DET_DEFAULTS, csv_text=LATLON_CSV, aoi_mode="latlon", **LATLON_BOX, view_mode="3d",
    grid_spacing_m=8000, iso_mw=2,
)
MAP_DESIGN = {
    "mode": "map", "west": -103.2, "east": -101.0, "south": 31.0, "north": 32.8,
    "spacing": 3000,
    "weights": [{"lon": -102.2, "lat": 31.7, "sigma": 80000, "amplitude": 3}],
    "fixed": [[-102.6, 31.4], [-101.4, 32.5]], "brushes": [], "aoi": [],
    "n_new": 4, "min_distance": 8000, "n_iter": 4, "min_azimuth": 200, "seed": "3",
}
BOUNDS = {key: MAP_DESIGN[key] for key in ("west", "east", "south", "north")}


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(tmp_path))


def _post(client, route, payload):
    answer = client.post(route, json=payload)
    assert answer.status_code == 200, answer.text
    return answer.json()


PACKED = ("empty", "iso_mw", "color", "x", "y", "z", "i", "j", "k")


def _packed(mesh):
    return {key: mesh[key] for key in PACKED}


def _check_levels(shells, low, high):
    levels = [shell["iso_mw"] for shell in shells]
    assert levels == sorted(levels) and 0 < len(levels) <= MAX_SHELLS
    assert all(low < level < high for level in levels)
    assert all(not shell["empty"] for shell in shells)


# Deterministic ---------------------------------------------------------------

def test_deterministic_shells_equal_the_single_surfaces(client):
    plain = _post(client, "/api/deterministic/run", LATLON_3D)
    full = _post(client, "/api/deterministic/run", dict(LATLON_3D, shells=True))
    assert full["mesh"] == plain["mesh"]
    assert plain["shells"] is None
    _check_levels(full["shells"], full["volume_mw"]["min"], full["volume_mw"]["max"])
    for shell in full["shells"]:
        # A shell is exactly the surface the page gets when it asks for that one level.
        single = _post(client, "/api/deterministic/view",
                       {"run_id": plain["run_id"], "depth": 0, "iso_mw": shell["iso_mw"]})
        assert _packed(shell) == _packed(single["mesh"])

    view = _post(client, "/api/deterministic/view",
                 {"run_id": plain["run_id"], "depth": 0, "iso_mw": 2, "shells": True})
    assert [s["iso_mw"] for s in view["shells"]] == [s["iso_mw"] for s in full["shells"]]
    plain_view = _post(client, "/api/deterministic/view",
                       {"run_id": plain["run_id"], "depth": 0, "iso_mw": 2})
    assert plain_view["mesh"] == view["mesh"] and plain_view["shells"] is None


def test_deterministic_geo_round_trips_to_the_mesh(client):
    run = _post(client, "/api/deterministic/run", dict(LATLON_3D, shells=True))
    geo = run["geo"]
    mesh = run["mesh"]
    assert len(geo["mesh"]["lon"]) == len(mesh["x"]) > 0
    zone, letter = 13, "R"
    east, north = latlon_to_utm(geo["mesh"]["lat"], geo["mesh"]["lon"], zone, letter)
    assert np.max(np.abs(east / 1000.0 - np.asarray(mesh["x"]))) < 1e-3
    assert np.max(np.abs(north / 1000.0 - np.asarray(mesh["y"]))) < 1e-3
    east, north = latlon_to_utm(geo["stations"]["lat"], geo["stations"]["lon"], zone, letter)
    assert np.max(np.abs(east / 1000.0 - np.asarray(mesh["stations"]["x"]))) < 1e-3
    assert np.max(np.abs(north / 1000.0 - np.asarray(mesh["stations"]["y"]))) < 1e-3
    for shell in run["shells"]:
        assert len(shell["lon"]) == len(shell["x"])
        east, north = latlon_to_utm(shell["lat"], shell["lon"], zone, letter)
        assert np.max(np.abs(east / 1000.0 - np.asarray(shell["x"]))) < 1e-3
    # Stations sit inside the lon/lat box the run was asked for.
    lons = np.asarray(geo["stations"]["lon"])
    assert np.all((lons > -104) & (lons < -100))


def test_deterministic_square_mode_has_no_geo(client):
    payload = dict(DET_DEFAULTS, view_mode="3d", grid_spacing_m=4000, iso_mw=1.5, shells=True)
    run = _post(client, "/api/deterministic/run", payload)
    assert run["geo"] is None
    assert run["shells"] and all("lon" not in shell for shell in run["shells"])


def test_deterministic_2d_has_no_scene(client):
    run = _post(client, "/api/deterministic/run", dict(DET_DEFAULTS, shells=True))
    assert run["mesh"] is None and run["geo"] is None and run["shells"] is None


# Array design ----------------------------------------------------------------

def _map_volume(client, **extra):
    design = _post(client, "/api/array-design/run", MAP_DESIGN)
    best = design["designs"][design["best"]]
    payload = dict(SENS_DEFAULTS, x=design["x"], y=design["y"], weight=design["weight"],
                   stations=best["stations"], n_fixed=2, iso_mw="", mode="map")
    payload.update(extra)
    return design, best, _post(client, "/api/array-design/volume", payload)


def test_array_design_shells_equal_the_single_surfaces(client):
    _design, _best, plain = _map_volume(client)
    _design, _best, full = _map_volume(client, shells=True, **BOUNDS)
    assert full["mesh"] == plain["mesh"]
    assert plain["shells"] is None and plain["geo"] is None
    _check_levels(full["shells"], full["vmin"] - 1e-3, full["vmax"] + 1e-3)
    for shell in full["shells"]:
        _d, _b, single = _map_volume(client, iso_mw=shell["iso_mw"])
        assert _packed(shell) == _packed(single["mesh"])


def test_array_design_geo_matches_the_design_projection(client):
    _design, best, run = _map_volume(client, shells=True, **BOUNDS)
    geo = run["geo"]
    assert not run["mesh"]["empty"]
    lat0 = 0.5 * (BOUNDS["south"] + BOUNDS["north"])
    m_lon = metres_per_deg_lon(lat0)
    x_m = (np.asarray(geo["mesh"]["lon"]) - BOUNDS["west"]) * m_lon
    y_m = (np.asarray(geo["mesh"]["lat"]) - BOUNDS["south"]) * M_PER_DEG_LAT
    assert np.max(np.abs(x_m / 1000.0 - np.asarray(run["mesh"]["x"]))) < 1e-3
    assert np.max(np.abs(y_m / 1000.0 - np.asarray(run["mesh"]["y"]))) < 1e-3
    # The fixed stations come back where the user put them on the map.
    assert geo["stations"]["lon"][0] == pytest.approx(-102.6, abs=1e-4)
    assert geo["stations"]["lat"][0] == pytest.approx(31.4, abs=1e-4)
    assert geo["stations"]["lon"][1] == pytest.approx(-101.4, abs=1e-4)
    ring = geo["boundary"][0]
    assert min(ring["lon"]) >= BOUNDS["west"] - 1e-6 and max(ring["lon"]) <= BOUNDS["east"] + 1e-6


def test_array_design_xy_has_no_geo(client):
    design = _post(client, "/api/array-design/run", {
        "mode": "xy", "xmin": 0, "xmax": 50000, "ymin": 0, "ymax": 50000, "spacing": 2500,
        "weights": [], "fixed": [], "brushes": [], "aoi": [],
        "n_new": 4, "min_distance": 4000, "n_iter": 3, "min_azimuth": 180, "seed": "7",
    })
    best = design["designs"][design["best"]]
    run = _post(client, "/api/array-design/volume", dict(
        SENS_DEFAULTS, x=design["x"], y=design["y"], weight=design["weight"],
        stations=best["stations"], n_fixed=0, shells=True, **BOUNDS))
    assert run["geo"] is None
    assert all("lon" not in shell for shell in run["shells"] or [])


def test_shells_flag_must_be_a_real_bool(client):
    answer = client.post("/api/deterministic/run", json=dict(LATLON_3D, shells="yes"))
    assert answer.status_code in (400, 422)


# Level choice ----------------------------------------------------------------

def test_shell_levels_inside_the_range_and_thinned():
    volume = np.array([[[0.2, 3.7]]])
    assert shell_levels(volume, [-1, 0, 0.5, 1, 4]) == [0.5, 1.0]
    wide = np.array([[[-2.0, 5.0, np.nan]]])
    choices = [-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4]
    picked = shell_levels(wide, choices)
    assert len(picked) == MAX_SHELLS
    assert picked[0] == -1 and picked[-1] == 4 and picked == sorted(picked)
    assert shell_levels(np.full((1, 1, 2), np.nan), choices) == []
