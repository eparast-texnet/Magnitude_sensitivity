"""Map layers of the deterministic tool: Ml display, contours, catalog events, station
labels, shapefile layers and the saved figure's parameter table. None of them may
change a number.
"""

import base64
import json
import struct

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cases import DET_DEFAULTS, LATLON_CSV, LONLAT_RING, UTM13_PRJ, WGS84_PRJ, polygon_shp
from magnitude_sensitivity.api.app import create_app
from magnitude_sensitivity.deterministic import layers, render, service

LATLON_RUN = dict(
    DET_DEFAULTS, csv_text=LATLON_CSV, aoi_mode="latlon",
    lon_min=-102.6, lon_max=-101.5, lat_min=31.4, lat_max=32.4, grid_spacing_m=5000,
)
# TexNet catalog export: "Local Magnitude" and "(WGS84)" units in the column names.
TEXNET_CATALOG = """Origin Date,Origin Time,Local Magnitude,Latitude (WGS84),Longitude (WGS84),Depth of Hypocenter (Km. Rel to Ground Surface)
2024-01-01,00:00:01,2.1,31.9,-102.0,5.3
2024-01-02,00:00:01,3.4,32.1,-101.9,6.0
2024-01-03,00:00:01,1.5,35.0,-97.0,4.0
2024-01-04,00:00:01,,31.8,-102.1,4.0
"""


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def no_basemap(_ax):
        raise RuntimeError("offline")

    monkeypatch.setattr(render, "add_basemap", no_basemap)


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(tmp_path))


def _part(name, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return {"name": name, "b64": base64.b64encode(data).decode("ascii")}


def _shp(records, shape_type):
    """A minimal .shp. records: list of record bodies (bytes) of one shape type."""
    out = b""
    for number, body in enumerate(records, start=1):
        out += struct.pack(">ii", number, len(body) // 2) + body
    header = struct.pack(">i", 9994) + b"\x00" * 20 + struct.pack(">i", (100 + len(out)) // 2)
    header += struct.pack("<ii", 1000, shape_type) + struct.pack("<8d", *([0.0] * 8))
    return header + out


def polyline_shp(lines):
    points = [pt for line in lines for pt in line]
    starts = list(np.cumsum([0] + [len(line) for line in lines[:-1]]))
    body = struct.pack("<i", 3) + struct.pack("<4d", 0, 0, 0, 0)
    body += struct.pack("<ii", len(lines), len(points))
    body += struct.pack("<" + "i" * len(lines), *[int(s) for s in starts])
    for x, y in points:
        body += struct.pack("<2d", x, y)
    return _shp([body], 3)


def point_shp(points):
    return _shp([struct.pack("<i", 1) + struct.pack("<2d", x, y) for x, y in points], 1)


FAULT = [(-102.4, 31.6), (-102.0, 31.9), (-101.7, 32.2)]   # open line
WELLS = [(-102.2, 31.7), (-101.9, 32.0)]


# Catalog -------------------------------------------------------------------------

def test_texnet_catalog_is_read_as_local_magnitude():
    events, how = layers.read_events(TEXNET_CATALOG)
    assert events.shape == (3, 4)
    assert events[:, 2].tolist() == [2.1, 3.4, 1.5]       # Ml as given, the blank row skipped
    assert events[:, 3].tolist() == [5.3, 6.0, 4.0]       # depth below the ground surface, km
    assert "Local Magnitude" in how and "Ml" in how and "Depth of Hypocenter" in how


def test_event_depth_column_choice_and_units():
    both = ("lat,lon,ml,Depth of Hypocenter (Km. Rel to MSL),Depth of Hypocenter (Km. Rel to Ground Surface)\n"
            "31.9,-102.0,2.0,4.2,5.1\n")
    assert layers.read_events(both)[0][0, 3] == 5.1
    assert layers.read_events("lat,lon,ml,depth (m)\n31.9,-102.0,2.0,3500\n")[0][0, 3] == 3.5
    assert np.isnan(layers.read_events("lat,lon,ml\n31.9,-102.0,2.0\n")[0][0, 3])


def test_plain_magnitude_is_read_as_mw_and_converted():
    events, how = layers.read_events("lat,lon,magnitude\n31.9,-102.0,2.0\n")
    assert events[0, 2] == pytest.approx((2.0 - 0.09) / 0.91)
    assert "Mw" in how
    as_ml, _ = layers.read_events("lat,lon,magnitude\n31.9,-102.0,2.0\n", "ml")
    assert as_ml[0, 2] == 2.0


def test_moment_magnitude_column_is_preferred_when_mw_is_chosen():
    both = "Latitude,Longitude,Moment Magnitude,Local Magnitude\n31.9,-102.0,2.0,2.5\n"
    assert layers.read_events(both)[0][0, 2] == 2.5                  # auto: the Ml column
    assert layers.read_events(both, "mw")[0][0, 2] == pytest.approx((2.0 - 0.09) / 0.91)


def test_catalog_errors_are_input_errors():
    assert layers.read_events("")[0].shape == (0, 4)
    with pytest.raises(ValueError, match="Missing: magnitude"):
        layers.read_events("lat,lon\n1,2\n")
    with pytest.raises(ValueError, match="no rows"):
        layers.read_events("lat,lon,mag\nx,y,z\n")
    with pytest.raises(ValueError, match="auto, ml or mw"):
        layers.read_events("lat,lon,mag\n1,2,3\n", "mb")


def test_run_draws_only_events_inside_the_map(client, tmp_path):
    run = client.post("/api/deterministic/run", json=dict(LATLON_RUN, events_csv=TEXNET_CATALOG)).json()
    assert run["ok"]
    assert "3 catalog events, 2 inside the map." in run["log"]
    display = json.loads((tmp_path / "results" / run["run_id"] / "display.json").read_text())
    assert sorted((e[2], e[3]) for e in display["events"]) == [(2.1, 5.3), (3.4, 6.0)]
    assert run["scene_layers"] is None                    # a 2D run has no 3D view


def test_utm_run_places_events_in_kilometres(client, tmp_path):
    # The example array is easting/northing in UTM 13R; 31.5 N, -105 E lies at about 500 km E.
    catalog = "lat,lon,ml\n0.05,-105.0,1.0\n"
    payload = dict(DET_DEFAULTS, events_csv=catalog, east_min=480, east_max=520, north_min=0, north_max=20,
                   csv_text="station,easting,northing\nS1,490000,5000\nS2,510000,15000\n")
    run = client.post("/api/deterministic/run", json=payload).json()
    display = json.loads((tmp_path / "results" / run["run_id"] / "display.json").read_text())
    (lon, lat, ml, depth), = display["events"]
    assert (lon, lat, ml, depth) == (-105.0, 0.05, 1.0, None)
    (x,), (y,), (ml,) = layers.events_on_plan(display["events"], False, 13, "R")
    assert 499 < x < 501 and 5 < y < 6 and ml == 1.0


# Numbers stay the same -------------------------------------------------------------

def test_display_options_do_not_change_the_numbers(client):
    plain = client.post("/api/deterministic/run", json=LATLON_RUN).json()
    layer = client.post("/api/deterministic/layer", json={"shapefile": [
        _part("faults.shp", polyline_shp([FAULT])), _part("faults.prj", WGS84_PRJ)]}).json()
    dressed = client.post("/api/deterministic/run", json=dict(
        LATLON_RUN, events_csv=TEXNET_CATALOG, map_style="contours", station_labels=False,
        f_min="1", f_max="20", overlays=[dict(layer, label="Faults", color="#7a1f1f")],
    )).json()
    assert dressed["stats"] == plain["stats"]
    assert dressed["stations"] == plain["stations"]
    assert dressed["log"].startswith(plain["log"].rsplit("\n", 1)[0])


# Frequency band and parameter table --------------------------------------------------

def test_frequency_band_is_optional_but_checked(client):
    for f_min, f_max in (("2", "1"), ("-1", "2"), ("1", "x")):
        answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, f_min=f_min, f_max=f_max))
        assert answer.status_code == 400 and "frequency" in answer.json()["error"]
    assert client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, f_min="1", f_max="2")).json()["ok"]


def test_parameter_rows():
    rows = dict(layers.parameter_rows({
        "Vp": 3000.0, "Vs": 1800.0, "Q": 140.0, "delta_sigma": 1e6, "rho": 2500.0,
        "f_min": 1.0, "f_max": 2.0, "u_mean": 1e-8,
    }))
    assert rows == {
        "Vp": "3000 m/s", "Vs": "1800 m/s", "Q": "140", "Stress drop": "1 MPa",
        "Density": "2500 kg/m³", "Noise frequency": "1–2 Hz", "Average noise": "1.00e-08 m/s",
    }
    assert dict(layers.parameter_rows({
        "Vp": 1.0, "Vs": 1.0, "Q": 1.0, "delta_sigma": 1000.0, "rho": 1.0,
        "f_min": None, "f_max": None, "u_mean": None,
    }))["Noise frequency"] == "—"
    assert layers.parameter_rows(None) == []


@pytest.mark.parametrize("view_mode", ["2d", "3d"])
def test_figure_with_everything_on(client, monkeypatch, view_mode):
    layer = client.post("/api/deterministic/layer", json={"shapefile": [
        _part("wells.shp", point_shp(WELLS)), _part("wells.prj", WGS84_PRJ)]}).json()
    run = client.post("/api/deterministic/run", json=dict(
        LATLON_RUN, view_mode=view_mode, events_csv=TEXNET_CATALOG, map_style="contours",
        f_min="1", f_max="2", overlays=[dict(layer, label="Wells $1$ & co", color="not a colour")],
    )).json()
    assert run["ok"], run
    original = service.figure_png
    monkeypatch.setattr(service, "figure_png", lambda payload, store: original(payload, store, dpi=40))
    figure = client.post("/api/deterministic/figure", json={"run_id": run["run_id"], "depth": 2000})
    assert figure.status_code == 200 and figure.content[:4] == b"\x89PNG"


# Shapefile layers ---------------------------------------------------------------------

def test_layer_keeps_open_lines_and_points(client):
    lines = client.post("/api/deterministic/layer", json={"shapefile": [
        _part("faults.shp", polyline_shp([FAULT, FAULT[:2]])), _part("faults.prj", WGS84_PRJ)]}).json()
    assert lines["ok"] and lines["name"] == "faults.shp"
    assert lines["lines"] == [[list(p) for p in FAULT], [list(p) for p in FAULT[:2]]]
    assert lines["points"] == [] and lines["n_vertices"] == 5
    points = client.post("/api/deterministic/layer", json={"shapefile": [_part("w.shp", point_shp(WELLS))]}).json()
    assert points["points"] == [list(p) for p in WELLS] and points["lines"] == []
    polygon = client.post("/api/deterministic/layer", json={"shapefile": [
        _part("aoi.shp", polygon_shp([LONLAT_RING]))]}).json()
    assert len(polygon["lines"]) == 1 and len(polygon["lines"][0]) == len(LONLAT_RING)


def test_projected_layer_is_converted_to_lonlat(client):
    utm_line = [(740000.0, 3490000.0), (800000.0, 3560000.0)]
    layer = client.post("/api/deterministic/layer", json={"shapefile": [
        _part("f.shp", polyline_shp([utm_line])), _part("f.prj", UTM13_PRJ)]}).json()
    (lon0, lat0), (lon1, lat1) = layer["lines"][0]
    assert -103 < lon0 < -102 and 31 < lat0 < 32 and lon1 > lon0 and lat1 > lat0


def test_large_layer_is_thinned():
    line = np.column_stack([np.linspace(-103, -101, 5000), np.linspace(31, 33, 5000)])
    lines, points = layers.bound_layer([line] * 30, np.zeros((5000, 2)))
    assert sum(len(l) for l in lines) <= layers.MAX_LINE_VERTICES
    assert all(l[0] == [-103.0, 31.0] and l[-1] == [-101.0, 33.0] for l in lines)
    assert len(points) <= layers.MAX_LAYER_POINTS


def test_layer_errors(client):
    answer = client.post("/api/deterministic/layer", json={"shapefile": [_part("x.dbf", b"")]})
    assert answer.status_code == 400 and ".shp" in answer.json()["error"]
    answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, overlays=[{"label": "", "lines": []}]))
    assert answer.status_code == 400 and "legend label" in answer.json()["error"]
    answer = client.post("/api/deterministic/run", json=dict(
        DET_DEFAULTS, overlays=[{"label": "A", "lines": [[["a", 1], [2, 3]]]}]))
    assert answer.status_code == 400 and "not numbers" in answer.json()["error"]
    many = [{"label": str(i), "points": [[0, 0]]} for i in range(layers.MAX_LAYERS + 1)]
    answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, overlays=many))
    assert answer.status_code == 400 and "At most" in answer.json()["error"]


def test_layer_colours_are_checked():
    cleaned = layers.clean_layers([
        {"label": "a", "color": "#00ff00", "points": [[1, 2]]},
        {"label": "b", "color": "red; background:url(x)", "points": [[1, 2]]},
    ])
    assert [c["color"] for c in cleaned] == ["#00ff00", layers.LAYER_COLORS[1]]


# Changes after the run ----------------------------------------------------------------

def test_view_updates_labels_style_and_layers(client, tmp_path):
    run = client.post("/api/deterministic/run", json=LATLON_RUN).json()
    path = tmp_path / "results" / run["run_id"] / "display.json"
    before = json.loads(path.read_text())
    assert before["station_labels"] is True and before["contours"] is False and before["overlays"] == []

    view = client.post("/api/deterministic/view", json={
        "run_id": run["run_id"], "depth": 2000, "station_labels": False, "map_style": "contours",
        "overlays": [{"label": "Wells", "points": [list(p) for p in WELLS]}],
    }).json()
    assert view["ok"] and view["stations"] == run["stations"]
    after = json.loads(path.read_text())
    assert after["station_labels"] is False and after["contours"] is True
    assert [o["label"] for o in after["overlays"]] == ["Wells"]

    # A view request without these keys keeps them.
    client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 3000})
    assert json.loads(path.read_text()) == after
    answer = client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 2000, "map_style": "x"})
    assert answer.status_code == 400


def test_run_saved_before_display_settings_still_views(client, tmp_path):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    (tmp_path / "results" / run["run_id"] / "display.json").unlink()
    assert client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 3000}).json()["ok"]


# Drawing ---------------------------------------------------------------------------------

def test_figure_is_drawn_in_local_magnitude():
    x, y = np.meshgrid(np.arange(5.0), np.arange(4.0))
    combo = 0.5 + 0.2 * x + 0.1 * y
    fig = render._plan_figure(combo, x, y, [1.0], [1.0], -0.5, 4.0, "E", "N", "t", None, None,
                              False, 1.0, contours=True)
    cbar_ax = fig.axes[-1]
    assert cbar_ax.get_ylabel() == "Ml"
    low, high = cbar_ax.get_ylim()
    assert low == pytest.approx((-0.5 - 0.09) / 0.91) and high == pytest.approx((4.0 - 0.09) / 0.91)
    render.plt.close(fig)


def test_layers_off_the_map_get_no_legend_entry():
    x, y = np.meshgrid(np.linspace(-102, -101, 5), np.linspace(31, 32, 4))
    here = {"label": "Here", "color": "#000000", "lines": [np.array([[-101.8, 31.2], [-101.2, 31.8]])],
            "points": np.zeros((0, 2))}
    away = {"label": "Away", "color": "#111111", "lines": [], "points": np.array([[-97.0, 35.0]])}
    fig = render._plan_figure(np.ones((4, 5)), x, y, [-101.5], [31.5], -0.5, 4.0, "Lon", "Lat", "t",
                              None, None, False, 1.0, overlays=[here, away])
    legend = fig.axes[0].get_legend()
    assert [t.get_text() for t in legend.get_texts()] == ["Here"]
    assert fig.axes[0].get_xlim() == pytest.approx((-102, -101), abs=0.2)
    render.plt.close(fig)


def test_3d_view_gets_events_at_depth_and_layers(client):
    payload = dict(LATLON_RUN, view_mode="3d", events_csv=TEXNET_CATALOG, grid_spacing_m=10000,
                   overlays=[{"label": "Fault", "color": "#143d73", "lines": [[list(p) for p in FAULT]]},
                             {"label": "Wells", "points": [list(p) for p in WELLS]}])
    run = client.post("/api/deterministic/run", json=payload).json()
    scene = run["scene_layers"]
    events = scene["events"]
    assert sorted(zip(events["ml"], events["depth"])) == [(2.1, 5.3), (3.4, 6.0)]
    assert len(events["color"]) == 2 and all(len(c) == 3 for c in events["color"])
    # Scene x/y are UTM km, like the mesh; lon/lat for the map view.
    station_x = run["mesh"]["stations"]["x"]
    assert min(station_x) - 50 < events["x"][0] < max(station_x) + 50
    assert sorted(events["lon"]) == [-102.0, -101.9]
    fault, wells = scene["layers"]
    assert fault["label"] == "Fault" and fault["color"] == "#143d73"
    assert fault["lines"][0]["lon"] == [p[0] for p in FAULT] and len(fault["lines"][0]["x"]) == 3
    assert wells["lines"] == [] and wells["points"]["lat"] == [p[1] for p in WELLS]

    # Unticking every layer in a view request leaves the events only.
    view = client.post("/api/deterministic/view", json={
        "run_id": run["run_id"], "depth": 2000, "iso_mw": 1, "overlays": []}).json()
    assert view["scene_layers"]["layers"] == [] and view["scene_layers"]["events"] == events
    plain = client.post("/api/deterministic/run", json=dict(LATLON_RUN, view_mode="3d", grid_spacing_m=10000)).json()
    assert plain["scene_layers"] is None


def test_contour_levels_are_whole_steps():
    assert layers.CONTOUR_STEP_ML == 0.2
    assert render._contour_levels(-0.65, 0.3).tolist() == [-0.6, -0.4, -0.2, 0.0, 0.2]
    assert render._contour_levels(1.01, 1.1).tolist() == []
