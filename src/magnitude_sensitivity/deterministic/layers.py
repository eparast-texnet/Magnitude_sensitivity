"""What is drawn on top of the magnitude map: catalog events, shapefile layers,
contour lines, station labels and the parameter table of the saved figure.

None of it changes the calculation. The map itself is shown in local magnitude,
Ml = (Mw - 0.09) / 0.91; the colour limits are still entered as Mw.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import io
import json
import math
import os
import re

import numpy as np
import pandas as pd

from .coords import latlon_to_utm

# Colours given to shapefile layers in the order they are added (the page uses the same list).
LAYER_COLORS = (
    "#7a1f1f", "#143d73", "#0e6b3c", "#6b3fa0",
    "#8a4b08", "#0e6168", "#8a2f6b", "#3d4a12",
)
MAX_LAYERS = 12
MAX_LINE_VERTICES = 20000      # per layer, after thinning
MAX_LAYER_POINTS = 2000        # per layer
MAX_LABEL = 80
CONTOUR_STEP_ML = 0.2
DISPLAY_FILE = "display.json"

_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def mw_to_ml(values):
    """Local magnitude shown on the map: Ml = (Mw - 0.09) / 0.91."""
    return (np.asarray(values, dtype=float) - 0.09) / 0.91


# Catalog events -------------------------------------------------------------------

def _key(column):
    return re.sub(r"\s+", " ", str(column).replace("_", " ").strip().lower())


def _find(columns, *names):
    """First column whose name is one of `names`, or starts with one followed by " (" (units)."""
    keys = [(_key(c), c) for c in columns]
    for name in names:
        for key, original in keys:
            if key == name:
                return original
    for name in names:
        for key, original in keys:
            if key.startswith(name) and key[len(name)] in " (":
                return original
    return None


_ML_COLUMNS = ("local magnitude", "ml")
_MW_COLUMNS = ("moment magnitude", "mw")
_ANY_COLUMNS = ("magnitude", "mag")


def _magnitude_column(columns, mag_type):
    """(column, "ml" or "mw") for the catalog magnitude.

    "auto" takes the type from the column name (Local Magnitude or ML is Ml, Moment
    Magnitude or MW is Mw; a Local Magnitude column wins when both exist). A plain
    "magnitude" column has no type, so "auto" reads it as Mw.
    "ml" or "mw" prefers a column of that type and otherwise reads the plain one as that type.
    """
    if mag_type == "ml":
        return _find(columns, *_ML_COLUMNS) or _find(columns, *_ANY_COLUMNS), "ml"
    if mag_type == "mw":
        return _find(columns, *_MW_COLUMNS) or _find(columns, *_ANY_COLUMNS), "mw"
    column = _find(columns, *_ML_COLUMNS)
    if column is not None:
        return column, "ml"
    column = _find(columns, *_MW_COLUMNS)
    if column is not None:
        return column, "mw"
    return _find(columns, *_ANY_COLUMNS), "mw"


# Depth below the ground surface is what the model's depth axis means; a depth
# relative to sea level is only used when it is the only one.
_DEPTH_COLUMNS = (
    "depth of hypocenter (km. rel to ground surface)", "depth ground km", "depth (km)", "depth km",
    "depth of hypocenter", "depth",
)


def _depth_km(table):
    """Hypocentre depth in km per row (NaN where missing), and the column used (or None)."""
    column = _find(table.columns, *_DEPTH_COLUMNS)
    if column is None:
        return np.full(len(table), np.nan), None
    depth = pd.to_numeric(table[column], errors="coerce").to_numpy(dtype=float)
    key = _key(column)
    if key.endswith(" m") or "(m)" in key or key.endswith(" meters") or key.endswith(" metres"):
        depth = depth / 1000.0
    return depth, column


def read_events(csv_text, mag_type="auto"):
    """Catalog events as rows of longitude, latitude, Ml, depth (km, NaN when not given),
    plus a note on how they were read.

    Empty text means no catalog. Rows without a position or magnitude are skipped.
    """
    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        return np.zeros((0, 4), dtype=float), None
    mag_type = str(mag_type or "auto").strip().lower()
    if mag_type not in ("auto", "ml", "mw"):
        raise ValueError("Catalog magnitude type must be auto, ml or mw.")
    try:
        table = pd.read_csv(io.StringIO(text))
    except Exception as exc:
        raise ValueError("The event catalog could not be read as CSV: " + str(exc)) from exc
    lat_col = _find(table.columns, "latitude", "lat")
    lon_col = _find(table.columns, "longitude", "lon", "long")
    mag_col, kind = _magnitude_column(table.columns, mag_type)
    missing = [
        label for label, column in (("latitude", lat_col), ("longitude", lon_col), ("magnitude", mag_col))
        if column is None
    ]
    if missing:
        raise ValueError(
            "The event catalog needs latitude, longitude and magnitude columns "
            "(for example Local Magnitude). Missing: " + ", ".join(missing) + "."
        )
    lat = pd.to_numeric(table[lat_col], errors="coerce").to_numpy(dtype=float)
    lon = pd.to_numeric(table[lon_col], errors="coerce").to_numpy(dtype=float)
    mag = pd.to_numeric(table[mag_col], errors="coerce").to_numpy(dtype=float)
    keep = np.isfinite(lat) & np.isfinite(lon) & np.isfinite(mag)
    if not np.any(keep):
        raise ValueError("The event catalog has no rows with latitude, longitude and magnitude.")
    ml = mag[keep] if kind == "ml" else mw_to_ml(mag[keep])
    depth, depth_col = _depth_km(table)
    how = (
        f"Catalog magnitudes from '{mag_col}' read as Ml."
        if kind == "ml"
        else f"Catalog magnitudes from '{mag_col}' read as Mw and shown as Ml."
    )
    if depth_col is not None:
        how += f" Depths (3D view) from '{depth_col}'."
    return np.column_stack([lon[keep], lat[keep], ml, depth[keep]]), how


def plot_xy(lonlat, geographic, zone, letter):
    """Longitude/latitude rows in the plan view's coordinates (degrees, or UTM km)."""
    lonlat = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    if geographic or len(lonlat) == 0:
        return lonlat.copy()
    east, north = latlon_to_utm(lonlat[:, 1], lonlat[:, 0], int(zone), str(letter or "R"))
    return np.column_stack([
        np.asarray(east, dtype=float).ravel() / 1000.0,
        np.asarray(north, dtype=float).ravel() / 1000.0,
    ])


def _event_rows(events):
    """Stored events as an (n, 4) array: longitude, latitude, Ml, depth km (NaN: not given)."""
    rows = [row for row in (events or []) if isinstance(row, (list, tuple)) and len(row) >= 4]
    if not rows:
        return np.zeros((0, 4), dtype=float)
    return np.array([[np.nan if v is None else float(v) for v in row[:4]] for row in rows], dtype=float)


def events_inside(events, x_plot, y_plot, geographic, zone, letter):
    """The events inside the map rectangle, as rows for display.json: [lon, lat, Ml, depth or None].

    Events beyond the map are left out, so a large catalog does not zoom the map out.
    """
    events = np.asarray(events, dtype=float)
    if events.ndim != 2 or events.shape[0] == 0:
        return []
    xy = plot_xy(events[:, :2], geographic, zone, letter)
    x_plot = np.asarray(x_plot, dtype=float)
    y_plot = np.asarray(y_plot, dtype=float)
    inside = (
        (xy[:, 0] >= np.nanmin(x_plot)) & (xy[:, 0] <= np.nanmax(x_plot))
        & (xy[:, 1] >= np.nanmin(y_plot)) & (xy[:, 1] <= np.nanmax(y_plot))
    )
    return [
        [round(float(lon), 6), round(float(lat), 6), float(ml), None if not np.isfinite(depth) else float(depth)]
        for lon, lat, ml, depth in events[inside, :4]
    ]


def events_on_plan(events, geographic, zone, letter):
    """Stored events as (x, y, Ml) in plan-view coordinates, or None when there are none."""
    rows = _event_rows(events)
    if not len(rows):
        return None
    xy = plot_xy(rows[:, :2], geographic, zone, letter)
    return xy[:, 0], xy[:, 1], rows[:, 2]


# Shapefile layers -----------------------------------------------------------------

def _label(value):
    text = str(value or "").strip()[:MAX_LABEL]
    if not text:
        raise ValueError("Each shapefile layer needs a legend label.")
    return text


def _coords(raw, what):
    try:
        array = np.asarray(raw, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"The {what} of a shapefile layer are not numbers.") from exc
    if array.size == 0:
        return np.zeros((0, 2), dtype=float)
    if array.ndim != 2 or array.shape[1] < 2 or not np.all(np.isfinite(array[:, :2])):
        raise ValueError(f"The {what} of a shapefile layer must be [longitude, latitude] pairs.")
    return array[:, :2]


def clean_layers(raw):
    """Shapefile layers sent by the page: [{label, color, lines, points}], checked and bounded.

    Lines and points are longitude/latitude, as /api/deterministic/layer returned them.
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("overlays must be a list of shapefile layers.")
    if len(raw) > MAX_LAYERS:
        raise ValueError(f"At most {MAX_LAYERS} shapefile layers can be drawn at once.")
    layers = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError("Each shapefile layer must be an object.")
        color = str(item.get("color") or "")
        if not _HEX.fullmatch(color):
            color = LAYER_COLORS[index % len(LAYER_COLORS)]
        lines = [_coords(line, "lines") for line in (item.get("lines") or [])]
        lines = [line for line in lines if len(line) >= 2]
        points = _coords(item.get("points") or [], "points")
        if sum(len(line) for line in lines) > MAX_LINE_VERTICES or len(points) > MAX_LAYER_POINTS:
            raise ValueError("A shapefile layer has too many vertices. Add it again to thin it.")
        layers.append({
            "label": _label(item.get("label")),
            "color": color,
            "lines": [line.tolist() for line in lines],
            "points": points.tolist(),
        })
    return layers


def _thin(line, limit):
    """Every n-th vertex, keeping the last one, so a line has about `limit` vertices."""
    if len(line) <= limit:
        return line
    step = max(int(math.ceil((len(line) - 1) / float(max(limit - 1, 1)))), 1)
    kept = line[::step]
    if not np.array_equal(kept[-1], line[-1]):
        kept = np.vstack([kept, line[-1]])
    return kept


def bound_layer(lines, points):
    """Thin lines and points to the per-layer limits, rounding to about 0.1 m."""
    lines = [np.asarray(line, dtype=float) for line in lines if len(line) >= 2]
    lines = [_thin(line, 500) for line in lines]
    limit = 500
    while sum(len(line) for line in lines) > MAX_LINE_VERTICES and limit > 2:
        limit = max(2, limit // 2)
        lines = [_thin(line, limit) for line in lines]
    while sum(len(line) for line in lines) > MAX_LINE_VERTICES and len(lines) > 1:
        lines = lines[::2]
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    if len(points) > MAX_LAYER_POINTS:
        points = points[::int(math.ceil(len(points) / float(MAX_LAYER_POINTS)))]
    return (
        [np.round(line, 6).tolist() for line in lines],
        np.round(points, 6).tolist(),
    )


def layers_on_map(layers, geographic, zone, letter):
    """Saved layers in plan coordinates, ready to draw."""
    ready = []
    for item in layers or []:
        lines = [plot_xy(line, geographic, zone, letter) for line in item.get("lines") or [] if len(line) >= 2]
        points = item.get("points") or []
        points = plot_xy(points, geographic, zone, letter) if len(points) else np.zeros((0, 2))
        if not lines and len(points) == 0:
            continue
        ready.append({"label": item["label"], "color": item["color"], "lines": lines, "points": points})
    return ready


# The 3D view --------------------------------------------------------------------------

def _scene_xy(lonlat, zone, letter):
    """Longitude/latitude rows as the 3D scene's x/y (UTM km, like the mesh) and rounded lon/lat."""
    lonlat = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    km = plot_xy(lonlat, False, zone, letter)
    return {
        "x": np.round(km[:, 0], 4).tolist(), "y": np.round(km[:, 1], 4).tolist(),
        "lon": np.round(lonlat[:, 0], 6).tolist(), "lat": np.round(lonlat[:, 1], 6).tolist(),
    }


def scene_layers(display, vmin_mw, vmax_mw, zone, letter):
    """Catalog events and shapefile layers for the 3D view, or None when there are none.

    Events carry their depth (km below the surface; null when the catalog has none, drawn
    at the surface) and their colour on the map's Ml scale. Positions are given both in the
    scene's UTM kilometres (orbit view) and in longitude/latitude (map view).
    """
    import matplotlib.pyplot as plt

    rows = _event_rows(display.get("events"))
    events = None
    if len(rows):
        low, high = float(mw_to_ml(vmin_mw)), float(mw_to_ml(vmax_mw))
        colors = plt.get_cmap("jet")(np.clip((rows[:, 2] - low) / max(high - low, 1e-6), 0, 1))[:, :3]
        events = _scene_xy(rows[:, :2], zone, letter)
        events.update(
            ml=[round(float(v), 3) for v in rows[:, 2]],
            depth=[None if not np.isfinite(v) else round(float(v), 4) for v in rows[:, 3]],
            color=np.round(colors, 4).tolist(),
        )
    layers = []
    for item in display.get("overlays") or []:
        points = item.get("points") or []
        layers.append({
            "label": item["label"],
            "color": item["color"],
            "lines": [_scene_xy(line, zone, letter) for line in item.get("lines") or [] if len(line) >= 2],
            "points": _scene_xy(points, zone, letter) if len(points) else None,
        })
    if events is None and not layers:
        return None
    return {"events": events, "layers": layers}


# Display settings of a stored run -------------------------------------------------

def _flag(value, default):
    if value is None or value == "":
        return default
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "off", "no")
    return bool(value)


def _contours(map_style):
    style = str(map_style or "fill").strip().lower()
    if style not in ("fill", "contours"):
        raise ValueError("Map style must be fill or contours.")
    return style == "contours"


def display_from_payload(payload):
    """The run's display settings from the run request. They never change a number."""
    return {
        "contours": _contours(payload.get("map_style")),
        "station_labels": _flag(payload.get("station_labels"), True),
        "overlays": clean_layers(payload.get("overlays")),
    }


def update_display(display, payload):
    """Apply the settings a view request may change: labels, map style, shapefile layers."""
    display = dict(display)
    if "station_labels" in payload:
        display["station_labels"] = _flag(payload.get("station_labels"), True)
    if payload.get("map_style") not in (None, ""):
        display["contours"] = _contours(payload["map_style"])
    if "overlays" in payload:
        display["overlays"] = clean_layers(payload.get("overlays"))
    return display


def read_display(folder):
    """Stored display settings; a run saved before they existed gets the defaults."""
    path = folder / DISPLAY_FILE
    base = {"contours": False, "station_labels": True, "overlays": [], "events": [],
            "parameters": None}
    if not path.is_file():
        return base
    try:
        base.update(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return base


def write_display(folder, display):
    """Swap in a complete file, so a reader never sees half of one."""
    path = folder / DISPLAY_FILE
    partial = path.with_name(path.name + ".partial")
    partial.write_text(json.dumps(display), encoding="utf-8")
    os.replace(partial, path)


# Parameter table of the saved figure ----------------------------------------------

def frequency_range(payload):
    """Noise frequency band (Hz) for the saved figure, or (None, None) when not given.

    It is recorded only; it does not enter the magnitude calculation.
    """
    f_min = payload.get("f_min")
    f_max = payload.get("f_max")
    if f_min in (None, "") and f_max in (None, ""):
        return None, None
    try:
        f_min = float(f_min)
        f_max = float(f_max)
    except (TypeError, ValueError) as exc:
        raise ValueError("Noise frequency min and max must both be numbers.") from exc
    if not (np.isfinite(f_min) and np.isfinite(f_max)) or f_min < 0 or f_max <= f_min:
        raise ValueError("Noise frequency max must be greater than the minimum, and the minimum at least 0.")
    return f_min, f_max


def _stress_text(pascals):
    mpa = float(pascals) / 1.0e6
    if abs(mpa) >= 0.01:
        return f"{mpa:g} MPa"
    return f"{float(pascals):.3g} Pa"


def parameter_rows(params):
    """Rows of the saved figure's parameter table. A value not given shows as a dash."""
    if not params:
        return []
    f_min, f_max = params.get("f_min"), params.get("f_max")
    frequency = "—" if f_min is None or f_max is None else f"{f_min:g}–{f_max:g} Hz"
    u_mean = params.get("u_mean")
    return [
        ["Vp", f"{params['Vp']:g} m/s"],
        ["Vs", f"{params['Vs']:g} m/s"],
        ["Q", f"{params['Q']:g}"],
        ["Stress drop", _stress_text(params["delta_sigma"])],
        ["Density", f"{params['rho']:g} kg/m³"],
        ["Noise frequency", frequency],
        ["Average noise", "—" if u_mean is None else f"{u_mean:.2e} m/s"],
    ]
