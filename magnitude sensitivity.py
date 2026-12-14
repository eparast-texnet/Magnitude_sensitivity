# -*- coding: utf-8 -*-
"""
Browser front end for the homogeneous v9 magnitude-sensitivity calculation.

Run this file. A page opens at http://127.0.0.1:8765/
Enter stations, a rectangle, a lat/lon box, or a shapefile, then run.
A lat/lon area is drawn over a background map. 2D uses one depth.
3D draws that plan view plus an isosurface at a chosen Mw.
The magnitude equation is the current homogeneous closed form.
Ctrl+C stops the page.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import base64
import csv
import io
import json
import math
import re
import shutil
import socketserver
import struct
import sys
import threading
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

import matplotlib

matplotlib.use("Agg")
import matplotlib.patheffects as path_effects
import matplotlib.pyplot as plt
from matplotlib.path import Path as MplPath
import numpy as np
import pandas as pd
from scipy.special import lambertw

try:
    import utm
except ImportError:
    utm = None

HERE = Path(__file__).resolve().parent
HTML_PATH = HERE / "v9_web" / "index.html"
RESULTS = HERE / "v9_web" / "results"
PORT = 8765
MAX_CELLS = 30000
DEPTH_CHOICES = [0, 500, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 6000, 8000, 10000]
ISO_CHOICES = [-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4]
COMPUTE_LOCK = threading.Lock()


class QuietServer(socketserver.TCPServer):
    allow_reuse_address = True


_POINT_TYPES = {1, 11, 21}
_MULTI_TYPES = {8, 18, 28}
_POLY_TYPES = {3, 5, 13, 15, 23, 25}
_OVERLAY_COLORS = (
    "#7a1f1f", "#143d73", "#0e6b3c", "#6b3fa0",
    "#8a4b08", "#0e6168", "#8a2f6b", "#3d4a12",
)


def _match_col(columns, *candidates):
    cols = {str(c).lower().strip(): c for c in columns}
    for name in candidates:
        if name in cols:
            return cols[name]
    for key, original in cols.items():
        for name in candidates:
            if not key.startswith(name):
                continue
            rest = key[len(name):]
            if rest == "" or rest[0] in " (":
                return original
    return None


def _is_coord_or_name(column):
    key = str(column).lower().strip()
    reserved = (
        "latitude", "lat", "longitude", "lon", "long",
        "easting", "east", "northing", "north", "x", "y",
        "station", "station code", "stations", "name", "code",
        "network", "network code", "zone", "zone number", "zone letter",
    )
    return any(
        key == name or (key.startswith(name) and (key[len(name):] == "" or key[len(name)] in " ("))
        for name in reserved
    )


def _num(payload, key):
    try:
        value = float(payload[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a number") from exc
    if not np.isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return value


def _unit_scale(units):
    name = str(units).strip().lower()
    if name.startswith("mi"):
        return 1609.344
    if name.startswith("km"):
        return 1000.0
    return 1.0


def read_events(csv_text):
    """Longitude, latitude, and magnitude from an optional catalog. Empty text means no events."""
    if not str(csv_text or "").strip():
        return np.zeros((0, 3), dtype=float)
    table = read_table(csv_text)
    lat_col = _match_col(table.columns, "latitude", "lat")
    lon_col = _match_col(table.columns, "longitude", "lon", "long")
    mag_col = _match_col(table.columns, "magnitude", "mag", "mw", "ml")
    missing = [
        label for label, column in (("latitude", lat_col), ("longitude", lon_col), ("magnitude", mag_col))
        if column is None
    ]
    if missing:
        raise ValueError(
            "The event catalog needs latitude, longitude, and magnitude columns. Missing: "
            + ", ".join(missing) + "."
        )
    lat = pd.to_numeric(table[lat_col], errors="coerce").to_numpy(dtype=float)
    lon = pd.to_numeric(table[lon_col], errors="coerce").to_numpy(dtype=float)
    mag = pd.to_numeric(table[mag_col], errors="coerce").to_numpy(dtype=float)
    keep = np.isfinite(lat) & np.isfinite(lon) & np.isfinite(mag)
    if not np.any(keep):
        raise ValueError("The event catalog has no rows with latitude, longitude, and magnitude.")
    return np.column_stack([lon[keep], lat[keep], mag[keep]])


def read_table(csv_text):
    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("The station file is empty.")
    df = pd.read_csv(io.StringIO(text))
    if len(df) == 0:
        raise ValueError("The station file has no rows.")
    return df


def noise_columns(df):
    found = []
    for column in df.columns:
        if _is_coord_or_name(column):
            continue
        values = pd.to_numeric(df[column], errors="coerce")
        if int(values.notna().sum()) >= max(1, int(0.3 * len(df))):
            found.append(str(column))
    return found


def _utm_epsg(zone, letter):
    number = int(zone)
    if not 1 <= number <= 60:
        raise ValueError("UTM zone must be from 1 to 60.")
    return (32600 if str(letter).upper() >= "N" else 32700) + number


def latlon_to_utm(lat, lon, zone, letter):
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs(
            "EPSG:4326", f"EPSG:{_utm_epsg(zone, letter)}", always_xy=True
        )
        east, north = transformer.transform(lon, lat)
        return np.asarray(east, dtype=float), np.asarray(north, dtype=float)
    except Exception:
        if utm is None:
            raise ValueError("Lat/lon conversion needs pyproj or the utm package.")
        east = np.empty(lon.shape, dtype=float)
        north = np.empty(lat.shape, dtype=float)
        for i, (la, lo) in enumerate(zip(np.ravel(lat), np.ravel(lon))):
            try:
                e, n, _, _ = utm.from_latlon(
                    float(la), float(lo),
                    force_zone_number=int(zone),
                    force_zone_letter=str(letter),
                )
            except TypeError:
                e, n, _, _ = utm.from_latlon(
                    float(la), float(lo), force_zone_number=int(zone)
                )
            east.ravel()[i] = e
            north.ravel()[i] = n
        return east, north


def utm_to_latlon(east, north, zone, letter):
    east = np.asarray(east, dtype=float).ravel()
    north = np.asarray(north, dtype=float).ravel()
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs(
            f"EPSG:{_utm_epsg(zone, letter)}", "EPSG:4326", always_xy=True
        )
        lon, lat = transformer.transform(east, north)
        return np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
    except Exception:
        if utm is None:
            raise ValueError("Lat/lon conversion needs pyproj or the utm package.")
        lon = np.empty(east.shape, dtype=float)
        lat = np.empty(north.shape, dtype=float)
        northern = str(letter).upper() >= "N"
        for i, (e, n) in enumerate(zip(east, north)):
            la, lo = utm.to_latlon(float(e), float(n), int(zone), northern=northern)
            lat[i] = la
            lon[i] = lo
        return lon, lat


def _is_coordinate_column(column):
    key = str(column).lower().strip()
    reserved = (
        "latitude", "lat", "longitude", "lon", "long",
        "easting", "east", "northing", "north", "x", "y",
    )
    return any(
        key == name or (key.startswith(name) and (len(key) == len(name) or key[len(name)] in " ("))
        for name in reserved
    )


def _station_name_column(df):
    """Station label column. These files keep the name in the first column."""
    columns = list(df.columns)
    if not columns:
        return None
    named = _match_col(columns, "station code", "station", "stations", "sta", "site", "name")
    if named is not None and "network" in str(named).lower():
        named = _match_col(columns, "station code", "station", "stations", "sta", "site")
    first = columns[0]
    if not _is_coordinate_column(first) and "network" not in str(first).lower():
        return first
    return named


def station_frame(df, coord_mode, zone, letter):
    lat_col = _match_col(df.columns, "latitude", "lat")
    lon_col = _match_col(df.columns, "longitude", "lon", "long")
    east_col = _match_col(df.columns, "easting", "east", "x")
    north_col = _match_col(df.columns, "northing", "north", "y")
    name_col = _station_name_column(df)
    mode = str(coord_mode or "auto").lower()
    if mode == "auto":
        if lat_col and lon_col:
            mode = "latlon"
        elif east_col and north_col:
            mode = "utm"
        else:
            raise ValueError(
                "Need latitude/longitude or easting/northing columns. "
                f"Found: {list(df.columns)}"
            )
    if mode == "latlon":
        if not (lat_col and lon_col):
            raise ValueError("Lat/lon mode needs latitude and longitude columns.")
        lat = df[lat_col].to_numpy(dtype=float)
        lon = df[lon_col].to_numpy(dtype=float)
        east, north = latlon_to_utm(lat, lon, zone, letter)
    elif mode == "utm":
        if not (east_col and north_col):
            raise ValueError("Easting/northing mode needs those two columns.")
        east = df[east_col].to_numpy(dtype=float)
        north = df[north_col].to_numpy(dtype=float)
        lon = np.full(len(east), np.nan)
        lat = np.full(len(north), np.nan)
    else:
        raise ValueError("Coordinate mode must be auto, latlon, or utm.")
    if name_col:
        names = df[name_col].astype(str).str.strip().to_numpy()
    else:
        names = np.array([f"S{i+1:03d}" for i in range(len(df))], dtype=object)
    good = np.isfinite(east) & np.isfinite(north)
    return {
        "east": east[good],
        "north": north[good],
        "lon": np.asarray(lon, dtype=float)[good],
        "lat": np.asarray(lat, dtype=float)[good],
        "names": names[good],
        "index": np.flatnonzero(good),
        "mode": mode,
        "df": df.iloc[np.flatnonzero(good)].reset_index(drop=True),
    }


def mo_prefactor(u_values, rho, vp, vs, q_factor, k_stress, delta_sigma):
    """Closed-form Mo/R^3, one value per station. Same algebra as v9."""
    u_values = np.atleast_1d(np.asarray(u_values, dtype=float))
    f_rad = 4.0 / (3.0 * math.pi)
    c_u = u_values * (8.0 * np.pi**2 * rho * vp**3) / f_rad
    b_coef = (7.0 / 16.0) / ((2.0 * np.pi * k_stress * vs) ** 3)
    d_coef = delta_sigma / (b_coef * c_u)
    alpha = np.pi / (4.0 * q_factor * vp)
    w_value = np.real(lambertw(alpha * d_coef))
    return c_u * (alpha**2) * np.exp(w_value) / (w_value**2)


def combined_mw(stations, depth_m, x_axis, y_axis, k_sta, prefactor):
    xx, yy = np.meshgrid(x_axis, y_axis)
    n_sta = len(stations)
    diff = stations[:, None, :] - stations[None, :, :]
    nearest = np.argsort(np.sqrt(np.sum(diff * diff, axis=2)), axis=0)
    mw_all = np.empty((n_sta, xx.shape[0], xx.shape[1]), dtype=float)
    depth2 = float(depth_m) ** 2
    for i_sta in range(n_sta):
        radius = np.sqrt(
            (xx - stations[i_sta, 0]) ** 2
            + (yy - stations[i_sta, 1]) ** 2
            + depth2
        )
        radius = np.maximum(radius, 1e-6)
        moment = prefactor[i_sta] * (radius ** 3)
        mw_all[i_sta] = (2.0 / 3.0) * np.log10(moment) - 6.03
    k_use = min(int(k_sta), n_sta)
    grouped = np.empty_like(mw_all)
    for i_sta in range(n_sta):
        grouped[i_sta] = np.max(mw_all[nearest[:k_use, i_sta]], axis=0)
    return np.min(grouped, axis=0)


def write_shapefile(payload):
    parts = payload.get("shapefile") or []
    if not parts:
        raise ValueError("Upload the shapefile parts: .shp, .shx, .dbf, and .prj.")
    folder = RESULTS / "uploads" / uuid.uuid4().hex[:10]
    folder.mkdir(parents=True, exist_ok=True)
    shp = None
    for item in parts:
        name = Path(str(item.get("name") or "")).name
        if not name or name.startswith("."):
            continue
        dest = folder / name
        dest.write_bytes(base64.b64decode(item.get("b64") or ""))
        if dest.suffix.lower() == ".shp":
            shp = dest
    if shp is None:
        raise ValueError("The upload needs a .shp file, plus .shx, .dbf, and .prj.")
    return shp


def attach_sidecars(shp_path):
    """Copy .shx, .dbf, and .prj that share the shapefile name and were not uploaded."""
    folder = Path(shp_path).parent
    stem = Path(shp_path).stem
    present = {path.name.lower() for path in folder.iterdir() if path.is_file()}
    copied = []
    roots = []
    for directory in (HERE, Path.cwd()):
        resolved = directory.resolve()
        if resolved not in roots and resolved.is_dir():
            roots.append(resolved)
    for suffix in (".shx", ".dbf", ".prj", ".cpg", ".sbn", ".sbx"):
        if (stem + suffix).lower() in present:
            continue
        found = None
        for directory in roots:
            if directory == folder.resolve():
                continue
            for candidate in directory.iterdir():
                if candidate.is_file() and candidate.name.lower() == (stem + suffix).lower():
                    found = candidate
                    break
            if found is not None:
                break
        if found is None:
            continue
        shutil.copyfile(found, folder / (stem + suffix))
        copied.append(found.name)
        present.add((stem + suffix).lower())
    return copied


def _as_closed_ring(coords):
    """Keep a part only when it is already a closed loop, or nearly closed."""
    coords = np.asarray(coords, dtype=float)
    if coords.ndim != 2 or len(coords) < 4:
        return []
    coords = coords[:, :2]
    gap = float(np.hypot(coords[0, 0] - coords[-1, 0], coords[0, 1] - coords[-1, 1]))
    if gap == 0.0 or np.allclose(coords[0], coords[-1]):
        return [coords]
    span = float(np.max(np.ptp(coords, axis=0)))
    if span > 0.0 and gap <= 0.001 * span:
        return [np.vstack([coords, coords[0]])]
    return []


def _rings_from_shp_bytes(data):
    """Closed polygon and polyline rings from a .shp file, without geopandas or pyshp."""
    if len(data) < 100 or struct.unpack(">i", data[:4])[0] != 9994:
        raise ValueError("That file is not a shapefile (.shp).")
    rings = []
    offset = 100
    while offset + 8 <= len(data):
        content_bytes = struct.unpack(">i", data[offset + 4:offset + 8])[0] * 2
        start = offset + 8
        end = start + content_bytes
        if content_bytes < 44 or end > len(data):
            break
        body = data[start:end]
        shape_type = struct.unpack("<i", body[:4])[0]
        offset = end
        if shape_type not in _POLY_TYPES:
            continue
        num_parts, num_points = struct.unpack("<ii", body[36:44])
        if num_parts < 1 or num_points < 4:
            continue
        part_end = 44 + 4 * num_parts
        point_end = part_end + num_points * 16
        if point_end > len(body):
            continue
        parts = struct.unpack("<" + "i" * num_parts, body[44:part_end])
        flat = np.frombuffer(body[part_end:point_end], dtype="<f8").reshape(num_points, 2).copy()
        breaks = list(parts) + [num_points]
        for begin, stop in zip(breaks[:-1], breaks[1:]):
            rings.extend(_as_closed_ring(flat[begin:stop]))
    return rings


def _reproject_rings_to_lonlat(rings, prj_text):
    """Return rings as longitude, latitude. A projected .prj is transformed."""
    if prj_text and str(prj_text).strip():
        try:
            from pyproj import CRS, Transformer
        except ImportError:
            sample = np.vstack(rings)
            if float(np.nanmax(np.abs(sample))) <= 360.0:
                return rings
            raise ValueError(
                "This shapefile uses a projected coordinate system. "
                "Run this page with a Python that has pyproj, or upload a shapefile in longitude and latitude."
            )
        crs = CRS.from_user_input(prj_text)
        if crs.is_geographic:
            return rings
        transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        converted = []
        for ring in rings:
            lon, lat = transformer.transform(ring[:, 0], ring[:, 1])
            converted.append(np.column_stack([np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)]))
        return converted
    sample = np.vstack(rings)
    if float(np.nanmax(np.abs(sample))) <= 360.0:
        return rings
    raise ValueError(
        "Boundary coordinates are not longitude/latitude and the shapefile has no .prj."
    )


def _geometries_from_shp_bytes(data):
    """Lines, polygon edges, and points from a .shp file. Open lines are kept."""
    if len(data) < 100 or struct.unpack(">i", data[:4])[0] != 9994:
        raise ValueError("That file is not a shapefile (.shp).")
    lines = []
    points = []
    offset = 100
    while offset + 8 <= len(data):
        content_bytes = struct.unpack(">i", data[offset + 4:offset + 8])[0] * 2
        start = offset + 8
        end = start + content_bytes
        if content_bytes < 4 or end > len(data):
            break
        body = data[start:end]
        shape_type = struct.unpack("<i", body[:4])[0]
        offset = end
        if shape_type in _POINT_TYPES and len(body) >= 20:
            x_value, y_value = struct.unpack("<dd", body[4:20])
            points.append((float(x_value), float(y_value)))
            continue
        if shape_type in _MULTI_TYPES and len(body) >= 40:
            count = struct.unpack("<i", body[36:40])[0]
            stop = 40 + count * 16
            if count > 0 and stop <= len(body):
                flat = np.frombuffer(body[40:stop], dtype="<f8").reshape(count, 2).copy()
                points.extend((float(x_value), float(y_value)) for x_value, y_value in flat)
            continue
        if shape_type not in _POLY_TYPES or len(body) < 44:
            continue
        num_parts, num_points = struct.unpack("<ii", body[36:44])
        if num_parts < 1 or num_points < 2:
            continue
        part_end = 44 + 4 * num_parts
        point_end = part_end + num_points * 16
        if point_end > len(body):
            continue
        parts = struct.unpack("<" + "i" * num_parts, body[44:part_end])
        flat = np.frombuffer(body[part_end:point_end], dtype="<f8").reshape(num_points, 2).copy()
        breaks = list(parts) + [num_points]
        for begin, stop in zip(breaks[:-1], breaks[1:]):
            part = flat[begin:stop, :2]
            if len(part) >= 2:
                lines.append(part)
    return lines, points


def load_overlay_geometries(shp_path):
    """Overlay lines and points in longitude and latitude."""
    shp_path = Path(shp_path)
    lines, points = _geometries_from_shp_bytes(shp_path.read_bytes())
    if not lines and not points:
        raise ValueError("Shapefile has no lines, polygons, or points to draw.")
    prj = shp_path.with_suffix(".prj")
    prj_text = prj.read_text(encoding="utf-8", errors="replace") if prj.is_file() else ""
    if lines:
        lines = _reproject_rings_to_lonlat(lines, prj_text)
        lines = [_thin_polyline(np.asarray(line, dtype=float), limit=500) for line in lines]
    point_array = np.zeros((0, 2), dtype=float)
    if points:
        point_array = _reproject_rings_to_lonlat(
            [np.asarray(points, dtype=float).reshape(-1, 2)], prj_text
        )[0]
        if len(point_array) > 2000:
            step = int(np.ceil(len(point_array) / 2000.0))
            point_array = point_array[::step]
    return lines, point_array


def load_aoi_rings(shp_path):
    """Closed outline rings in longitude and latitude. Does not use the geomap script."""
    shp_path = Path(shp_path)
    rings = _rings_from_shp_bytes(shp_path.read_bytes())
    if not rings:
        raise ValueError(
            "Shapefile has no closed polygon or polyline boundaries. "
            "Each part needs to be a closed loop."
        )
    prj = shp_path.with_suffix(".prj")
    prj_text = prj.read_text(encoding="utf-8", errors="replace") if prj.is_file() else ""
    return _reproject_rings_to_lonlat(rings, prj_text)


def points_in_rings(lon, lat, rings):
    pts = np.column_stack([
        np.asarray(lon, dtype=float).ravel(),
        np.asarray(lat, dtype=float).ravel(),
    ])
    inside = np.zeros(len(pts), dtype=bool)
    for ring in rings or []:
        ring = np.asarray(ring, dtype=float)
        if ring.ndim != 2 or len(ring) < 3:
            continue
        inside |= MplPath(ring[:, :2], closed=True).contains_points(pts)
    return inside


def _mask_outside_rings(combo, volume, x_axis, y_axis, rings, zone, letter):
    """Hide magnitudes outside the shapefile. Depth changes and downloads use the same cut."""
    rings = [np.asarray(ring, dtype=float) for ring in (rings or []) if len(np.asarray(ring)) >= 3]
    if not rings:
        return combo, volume
    xx_m, yy_m = np.meshgrid(np.asarray(x_axis, dtype=float), np.asarray(y_axis, dtype=float))
    lon_m, lat_m = utm_to_latlon(xx_m, yy_m, int(zone), str(letter or "R"))
    inside = points_in_rings(lon_m, lat_m, rings).reshape(xx_m.shape)
    combo = np.where(inside, np.asarray(combo, dtype=float), np.nan)
    if volume is not None:
        volume = np.asarray(volume, dtype=float)
        if volume.ndim == 3 and volume.shape[1:] == inside.shape:
            volume = volume.copy()
            volume[:, ~inside] = np.nan
    return combo, volume


def axis_nodes(lo, hi, step):
    nodes = np.arange(float(lo), float(hi) + float(step) * 0.5, float(step))
    nodes = nodes[nodes <= float(hi) + 1e-6]
    if nodes.size == 0 or nodes[-1] < float(hi) - 1e-3:
        nodes = np.append(nodes, float(hi))
    return nodes


def limit_spacing(xmin, xmax, ymin, ymax, spacing, max_cells=MAX_CELLS):
    spacing = float(spacing)
    coarsened = False
    while True:
        nx = max(int(round((xmax - xmin) / spacing)) + 1, 2)
        ny = max(int(round((ymax - ymin) / spacing)) + 1, 2)
        if nx * ny <= max_cells or spacing > max(xmax - xmin, ymax - ymin):
            notes = []
            if coarsened:
                notes.append(f"Grid spacing coarsened to {spacing:.0f} m ({nx} × {ny}).")
            return spacing, notes
        spacing *= 1.5
        coarsened = True


def depth_nodes(z0, z1, dz, limit=10):
    z_lo, z_hi = sorted((abs(float(z0)), abs(float(z1))))
    step = max(abs(float(dz)), 1.0)
    notes = []
    nodes = axis_nodes(z_lo, z_hi, step)
    while len(nodes) > limit:
        step *= 1.5
        nodes = axis_nodes(z_lo, z_hi, step)
        notes = [f"Depth step coarsened to {step:.0f} m ({len(nodes)} levels)."]
    return nodes, notes


def _style(ax, xlabel, ylabel, title, equal_aspect=True):
    ax.set_xlabel(xlabel, fontsize=12, fontweight="bold")
    ax.set_ylabel(ylabel, fontsize=12, fontweight="bold")
    ax.set_title(title, fontsize=12, fontweight="bold")
    ax.tick_params(labelsize=10)
    for tick in ax.get_xticklabels() + ax.get_yticklabels():
        tick.set_fontweight("bold")
    if equal_aspect:
        ax.set_aspect("equal", adjustable="box")


def add_basemap(ax):
    import contextily as ctx

    providers = [
        getattr(getattr(ctx.providers, "Esri", None), "WorldImagery", None),
        getattr(getattr(ctx.providers, "OpenStreetMap", None), "Mapnik", None),
    ]
    last_err = None
    for source in providers:
        if source is None:
            continue
        try:
            ctx.add_basemap(ax, crs="EPSG:4326", source=source, attribution_size=6)
            return
        except Exception as err:
            last_err = err
    raise RuntimeError(str(last_err))


def _nice_km(span_km):
    target = max(float(span_km) / 5.0, 1e-6)
    power = 10 ** math.floor(math.log10(target))
    for factor in (1, 2, 5, 10):
        if factor * power >= target * 0.6:
            return float(factor * power)
    return float(10 * power)


def _add_map_furniture(ax, geographic):
    """North arrow and a round scale bar, in kilometres."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    span_x = abs(x1 - x0)
    span_y = abs(y1 - y0)
    if span_x <= 0 or span_y <= 0:
        return
    if geographic:
        lat = 0.5 * (y0 + y1)
        metres_per_deg = 111320.0 * max(math.cos(math.radians(lat)), 0.05)
        span_km = span_x * metres_per_deg / 1000.0

        def km_to_data(km):
            return km * 1000.0 / metres_per_deg
    else:
        span_km = span_x

        def km_to_data(km):
            return km
    bar_km = _nice_km(span_km)
    bar = km_to_data(bar_km)
    x_sign = 1.0 if x1 >= x0 else -1.0
    left = min(x0, x1) + 0.08 * span_x
    bottom = min(y0, y1) + 0.07 * span_y
    right = left + x_sign * bar
    tick = 0.012 * span_y
    ax.plot([left, right], [bottom, bottom], color="black", lw=2.2, solid_capstyle="butt", zorder=9, clip_on=False)
    ax.plot([left, left], [bottom - tick, bottom + tick], color="black", lw=1.3, zorder=9, clip_on=False)
    ax.plot([right, right], [bottom - tick, bottom + tick], color="black", lw=1.3, zorder=9, clip_on=False)
    label = f"{bar_km:g} km"
    ax.text(
        (left + right) / 2.0, bottom + 0.018 * span_y, label,
        ha="center", va="bottom", fontsize=9, fontweight="bold", color="black", zorder=9,
    )
    ax.annotate(
        "", xy=(0.94, 0.18), xytext=(0.94, 0.06),
        xycoords="axes fraction", textcoords="axes fraction",
        arrowprops=dict(arrowstyle="-|>", color="black", lw=1.6, mutation_scale=14),
        zorder=9,
    )
    ax.text(0.94, 0.19, "N", transform=ax.transAxes, ha="center", va="bottom", fontsize=12, fontweight="bold", zorder=9)


def _midpoint_sections(volume, depths, x_plot, y_plot, plan_depth_m):
    """East–west and north–south slices through the middle of the volume."""
    volume = np.asarray(volume, dtype=float)
    depths = np.asarray(depths, dtype=float)
    if volume.ndim != 3 or volume.shape[0] < 2 or volume.shape[0] != len(depths):
        return None
    order = np.argsort(np.abs(depths))
    z_km = np.abs(depths[order]) / 1000.0
    ordered = volume[order]
    x_grid = np.asarray(x_plot, dtype=float)
    y_grid = np.asarray(y_plot, dtype=float)
    if x_grid.ndim != 2 or y_grid.shape != x_grid.shape:
        return None
    if ordered.shape[1:] != x_grid.shape:
        return None
    x_vals = x_grid[x_grid.shape[0] // 2, :]
    y_vals = y_grid[:, y_grid.shape[1] // 2]
    ix = int(np.argmin(np.abs(x_vals - 0.5 * (x_vals[0] + x_vals[-1]))))
    iy = int(np.argmin(np.abs(y_vals - 0.5 * (y_vals[0] + y_vals[-1]))))
    return {
        "z_km": z_km,
        "x_line": x_grid[iy, :],
        "y_line": y_grid[:, ix],
        "ew": ordered[:, iy, :],
        "ns": ordered[:, :, ix],
        "x_cut": float(x_grid[iy, ix]),
        "y_cut": float(y_grid[iy, ix]),
        "plan_depth_km": abs(float(plan_depth_m)) / 1000.0,
    }


def mw_to_ml(values):
    """Local magnitude used on the map and contours. Ml = (Mw - 0.09) / 0.91."""
    return (np.asarray(values, dtype=float) - 0.09) / 0.91


def _event_sizes(magnitude):
    """Larger magnitude, larger circle. A single magnitude gets one medium size."""
    magnitude = np.asarray(magnitude, dtype=float)
    low = float(np.min(magnitude))
    high = float(np.max(magnitude))
    if high - low < 1e-6:
        return np.full(magnitude.shape, 70.0)
    fraction = (magnitude - low) / (high - low)
    return 24.0 + fraction * 210.0


def _events_xy(events, geographic, zone, letter):
    """Plot coordinates for catalog circles. events columns are longitude, latitude, magnitude."""
    events = np.asarray(events, dtype=float)
    if events.ndim != 2 or events.shape[0] == 0 or events.shape[1] < 3:
        return None
    lon = events[:, 0]
    lat = events[:, 1]
    mag = events[:, 2]
    if geographic:
        return lon, lat, mag
    east, north = latlon_to_utm(lat, lon, int(zone), str(letter or "R"))
    return np.asarray(east, dtype=float) / 1000.0, np.asarray(north, dtype=float) / 1000.0, mag


def _contour_levels(vmin, vmax, step=0.2):
    """Even Ml steps inside the color limits, such as -0.4, -0.2, 0.0, 0.2."""
    step = float(step)
    start = math.ceil((float(vmin) - 1e-9) / step) * step
    stop = math.floor((float(vmax) + 1e-9) / step) * step
    if not np.isfinite(start) or not np.isfinite(stop) or stop < start - 1e-9:
        return np.array([])
    count = int(round((stop - start) / step)) + 1
    return np.round(start + step * np.arange(count), 2)


def _add_contours(ax, x_plot, y_plot, field, vmin, vmax):
    """Black contour lines on the filled magnitude map, every 0.2 Ml."""
    field = np.asarray(field, dtype=float)
    if field.ndim != 2 or np.isfinite(field).sum() < 4:
        return
    levels = _contour_levels(vmin, vmax, 0.2)
    if len(levels) == 0:
        return
    try:
        lines = ax.contour(
            x_plot, y_plot, field, levels=levels, colors="black",
            linewidths=0.55, zorder=4,
        )
        ax.clabel(lines, inline=True, fontsize=7, fmt="%.2f")
    except Exception:
        return


def _draw_events(ax, events_xy, vmin, vmax):
    if events_xy is None:
        return
    x_value, y_value, magnitude = events_xy
    ax.scatter(
        x_value, y_value, c=magnitude, s=_event_sizes(magnitude),
        cmap="jet", vmin=vmin, vmax=vmax, marker="o",
        edgecolors="black", linewidths=0.45, zorder=8,
    )


def _plot_xy(lonlat, geographic, zone, letter):
    """Map longitude and latitude into the axes used by the plan view."""
    lonlat = np.asarray(lonlat, dtype=float)
    lon = lonlat[:, 0]
    lat = lonlat[:, 1]
    if geographic:
        return np.column_stack([lon, lat])
    east, north = latlon_to_utm(lat, lon, int(zone), str(letter or "R"))
    return np.column_stack([
        np.asarray(east, dtype=float) / 1000.0,
        np.asarray(north, dtype=float) / 1000.0,
    ])


def _ready_overlays(meta):
    """Saved shapefile layers in plan-view coordinates."""
    geographic = bool(meta.get("geographic"))
    zone = int(meta.get("utm_zone", 13))
    letter = str(meta.get("utm_letter") or "R")
    ready = []
    for item in meta.get("overlays") or []:
        lines = []
        for raw in item.get("lines") or []:
            array = np.asarray(raw, dtype=float)
            if array.ndim != 2 or array.shape[0] < 2 or array.shape[1] < 2:
                continue
            lines.append(_plot_xy(array[:, :2], geographic, zone, letter))
        points = np.asarray(item.get("points") or [], dtype=float)
        if points.ndim != 2 or points.shape[0] == 0 or points.shape[1] < 2:
            points = np.zeros((0, 2), dtype=float)
        else:
            points = _plot_xy(points[:, :2], geographic, zone, letter)
        if not lines and len(points) == 0:
            continue
        ready.append({
            "label": str(item.get("label") or "Layer"),
            "color": str(item.get("color") or "#111111"),
            "lines": lines,
            "points": points,
        })
    return ready


def _draw_overlays(ax, overlays):
    """Draw added shapefiles and a legend that uses each file's label."""
    if not overlays:
        return
    xlim = ax.get_xlim()
    ylim = ax.get_ylim()
    handles = []
    labels = []
    for item in overlays:
        color = item["color"]
        for line in item["lines"]:
            plotted, = ax.plot(
                line[:, 0], line[:, 1], color=color, lw=1.6,
                zorder=7, solid_capstyle="round",
            )
            plotted.set_path_effects([
                path_effects.Stroke(linewidth=3.6, foreground="white"),
                path_effects.Normal(),
            ])
        if len(item["points"]):
            ax.scatter(
                item["points"][:, 0], item["points"][:, 1],
                s=22, c=color, marker="o", linewidths=0.4,
                edgecolors="white", zorder=8,
            )
        handle, = ax.plot(
            [], [], color=color,
            lw=1.6 if item["lines"] else 0,
            linestyle="-" if item["lines"] else "None",
            marker="o" if len(item["points"]) else None,
            markersize=5,
        )
        handles.append(handle)
        labels.append(item["label"])
    ax.set_xlim(xlim)
    ax.set_ylim(ylim)
    if not handles:
        return
    legend = ax.legend(
        handles, labels, loc="upper left", framealpha=0.94,
        fontsize=8, borderpad=0.45, handlelength=1.8,
    )
    legend.set_zorder(12)
    for text in legend.get_texts():
        text.set_fontweight("bold")


def _draw_plan(ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
               xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
               equal_aspect=True, contours=False, events_xy=None, overlays=None):
    if geographic:
        ax.set_xlim(float(np.nanmin(x_plot)), float(np.nanmax(x_plot)))
        ax.set_ylim(float(np.nanmin(y_plot)), float(np.nanmax(y_plot)))
        try:
            add_basemap(ax)
        except Exception as err:
            ax.text(
                0.02, 0.98, f"Background map unavailable ({err})",
                transform=ax.transAxes, va="top", fontsize=8, color="0.2",
            )
    image = ax.pcolor(
        x_plot, y_plot, combo, cmap="jet", vmin=vmin, vmax=vmax,
        shading="auto", alpha=alpha, zorder=2,
    )
    if contours:
        _add_contours(ax, x_plot, y_plot, combo, vmin, vmax)
    if rings:
        for ring in rings:
            ax.plot(ring[:, 0], ring[:, 1], color="black", lw=0.6, zorder=4)
    elif box is not None:
        ax.plot(box[:, 0], box[:, 1], color="black", lw=1.0, zorder=4)
    ax.scatter(sta_x, sta_y, c="black", marker="v", s=28, linewidths=0.3, zorder=6)
    if sta_names is not None:
        for x_value, y_value, name in zip(sta_x, sta_y, sta_names):
            text = str(name).strip()
            if not text or text.lower() == "nan":
                continue
            if not (np.isfinite(x_value) and np.isfinite(y_value)):
                continue
            note = ax.annotate(
                text, (float(x_value), float(y_value)),
                textcoords="offset points", xytext=(7, 6),
                fontsize=9, fontweight="bold", color="black", zorder=10, clip_on=False,
                bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.9),
            )
            note.set_path_effects([path_effects.withStroke(linewidth=2.5, foreground="white")])
    _draw_events(ax, events_xy, vmin, vmax)
    _style(ax, xlabel, ylabel, title, equal_aspect=equal_aspect)
    _add_map_furniture(ax, geographic)
    _draw_overlays(ax, overlays)
    return image


def isosurface_triangles(volume, level, x_km, y_km, z_km):
    """Surface where the magnitude volume equals one Mw. Cells with NaN are skipped."""
    nz, ny, nx = volume.shape
    corners = (
        (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
        (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
    )
    edges = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )
    triangles = []
    for k in range(nz - 1):
        for j in range(ny - 1):
            for i in range(nx - 1):
                vals = []
                coords = []
                missing = False
                for ck, cj, ci in corners:
                    value = volume[k + ck, j + cj, i + ci]
                    if not np.isfinite(value):
                        missing = True
                        break
                    vals.append(float(value))
                    coords.append((x_km[i + ci], y_km[j + cj], z_km[k + ck]))
                if missing:
                    continue
                pts = []
                for a, b in edges:
                    va, vb = vals[a], vals[b]
                    if (va - level) * (vb - level) < 0.0 or va == level or vb == level:
                        if va == vb:
                            continue
                        t = (level - va) / (vb - va)
                        if t < 0.0 or t > 1.0:
                            continue
                        ca, cb = coords[a], coords[b]
                        pts.append(tuple(ca[d] + t * (cb[d] - ca[d]) for d in range(3)))
                if len(pts) < 3:
                    continue
                pts = np.unique(np.asarray(pts, dtype=float), axis=0)
                if len(pts) < 3:
                    continue
                center = pts.mean(axis=0)
                _, _, vh = np.linalg.svd(pts - center, full_matrices=False)
                normal = vh[-1]
                tangent = vh[0]
                bitangent = np.cross(normal, tangent)
                rel = pts - center
                order = np.argsort(np.arctan2(rel @ bitangent, rel @ tangent))
                pts = pts[order]
                for p in range(1, len(pts) - 1):
                    triangles.append((pts[0], pts[p], pts[p + 1]))
    return triangles


def _section_axes(fig, x_plot, y_plot):
    """Plan view, north–south slice on the right, east–west slice underneath."""
    x_span = 7.2
    x_range = max(float(np.nanmax(x_plot) - np.nanmin(x_plot)), 1e-9)
    y_range = max(float(np.nanmax(y_plot) - np.nanmin(y_plot)), 1e-9)
    y_span = float(np.clip(x_span * (y_range / x_range), 4.2, 8.2))
    ns_w, ew_h, cbar_w = 2.15, 2.05, 0.36
    left, right, bottom, top = 0.07, 0.86, 0.07, 0.90
    fig.set_size_inches(
        (x_span + ns_w + cbar_w) / (right - left),
        (y_span + ew_h) / (top - bottom),
    )
    grid = fig.add_gridspec(
        2, 3,
        width_ratios=[x_span, ns_w, cbar_w],
        height_ratios=[y_span, ew_h],
        left=left, right=right, bottom=bottom, top=top,
        wspace=0.08, hspace=0.16,
    )
    ax = fig.add_subplot(grid[0, 0])
    ax_ns = fig.add_subplot(grid[0, 1])
    ax_ew = fig.add_subplot(grid[1, 0])
    cax = fig.add_subplot(grid[:, 2])
    corner = fig.add_subplot(grid[1, 1])
    corner.axis("off")
    corner.set_facecolor("white")
    return ax, ax_ns, ax_ew, cax, corner


def _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel, contours=False):
    """Slices through the middle. Depth increases away from the plan view."""
    sec = dict(cmap="jet", vmin=vmin, vmax=vmax, shading="auto", alpha=alpha)
    ax_ew.pcolor(sections["x_line"], sections["z_km"], sections["ew"], **sec)
    ax_ns.pcolor(sections["z_km"], sections["y_line"], np.asarray(sections["ns"]).T, **sec)
    if contours:
        _add_contours(ax_ew, sections["x_line"], sections["z_km"], sections["ew"], vmin, vmax)
        _add_contours(ax_ns, sections["z_km"], sections["y_line"], np.asarray(sections["ns"]).T, vmin, vmax)
    z_deep = float(np.max(sections["z_km"]))
    z_shallow = float(np.min(sections["z_km"]))
    ax.axvline(sections["x_cut"], color="black", ls="--", lw=0.9, zorder=5)
    ax.axhline(sections["y_cut"], color="black", ls="--", lw=0.9, zorder=5)
    ax_ew.set_xlim(ax.get_xlim())
    ax_ew.set_ylim(z_deep, z_shallow)
    ax_ns.set_ylim(ax.get_ylim())
    ax_ns.set_xlim(z_shallow, z_deep)
    z_line = float(sections["plan_depth_km"])
    ax_ew.axhline(z_line, color="black", ls="--", lw=0.8, zorder=3)
    ax_ns.axvline(z_line, color="black", ls="--", lw=0.8, zorder=3)
    ax_ew.set_xlabel(xlabel, fontsize=11, fontweight="bold")
    ax_ew.set_ylabel("Depth (km)", fontsize=11, fontweight="bold")
    ax_ns.set_xlabel("Depth (km)", fontsize=11, fontweight="bold")
    ax_ew.set_title("E–W midpoint", fontsize=11, fontweight="bold", pad=2)
    ax_ns.set_title("N–S midpoint", fontsize=11, fontweight="bold")
    ax.tick_params(labelbottom=False)
    ax.set_xlabel("")
    ax_ns.tick_params(labelleft=False)
    for axis in (ax_ew, ax_ns):
        axis.tick_params(labelsize=9)
        for tick in axis.get_xticklabels() + axis.get_yticklabels():
            tick.set_fontweight("bold")
        axis.set_facecolor("white")


def _style_colorbar(cbar):
    """Keep the Ml tick numbers inside the figure."""
    cbar.set_label("Ml", fontsize=11, fontweight="bold", labelpad=8)
    cbar.ax.yaxis.set_major_formatter(plt.FormatStrFormatter("%.2f"))
    cbar.ax.tick_params(labelsize=9, pad=3)
    for tick in cbar.ax.get_yticklabels():
        tick.set_fontweight("bold")


def _stress_text(pascals):
    mpa = float(pascals) / 1.0e6
    if abs(mpa) >= 0.01:
        return f"{mpa:g} MPa"
    return f"{float(pascals):.3g} Pa"


def _parameter_rows(params):
    """Rows for the saved-figure table. Missing values stay blank."""
    if not params:
        return []
    f_min = params.get("f_min")
    f_max = params.get("f_max")
    if f_min is None or f_max is None:
        frequency = "—"
    else:
        frequency = f"{float(f_min):g}–{float(f_max):g} Hz"
    u_mean = params.get("u_mean")
    noise = "—" if u_mean is None else f"{float(u_mean):.2e} m/s"
    return [
        ["Vp", f"{float(params['Vp']):g} m/s"],
        ["Vs", f"{float(params['Vs']):g} m/s"],
        ["Q", f"{float(params['Q']):g}"],
        ["Stress drop", _stress_text(params["delta_sigma"])],
        ["Density", f"{float(params['rho']):g} kg/m³"],
        ["Noise frequency", frequency],
        ["Average noise", noise],
    ]


def _draw_parameter_table(ax, params):
    """Parameter table drawn only on the saved figure."""
    rows = _parameter_rows(params)
    if not rows:
        return
    ax.axis("off")
    ax.set_facecolor("white")
    table = ax.table(
        cellText=rows, colLabels=["Parameter", "Value"],
        loc="center", cellLoc="left",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1, 1.28)
    for (row, _col), cell in table.get_celld().items():
        cell.set_edgecolor("#1c2830")
        cell.set_linewidth(0.45)
        cell.set_facecolor("white")
        text = cell.get_text()
        text.set_color("#1c2830")
        if row == 0:
            text.set_fontweight("bold")


def _plan_figure(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                 xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                 sections=None, contours=False, events_xy=None, overlays=None,
                 parameters=None):
    combo = mw_to_ml(combo)
    vmin = float(np.asarray(mw_to_ml(vmin)).reshape(-1)[0])
    vmax = float(np.asarray(mw_to_ml(vmax)).reshape(-1)[0])
    if events_xy is not None:
        x_value, y_value, magnitude = events_xy
        events_xy = (x_value, y_value, mw_to_ml(magnitude))
    if sections:
        sections = dict(sections)
        sections["ew"] = mw_to_ml(sections["ew"])
        sections["ns"] = mw_to_ml(sections["ns"])
    if not sections:
        fig, ax = plt.subplots(figsize=(8, 7))
        image = _draw_plan(
            ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
            title, box, rings, geographic, alpha, sta_names=sta_names,
            contours=contours, events_xy=events_xy, overlays=overlays,
        )
        cbar = fig.colorbar(image, ax=ax, fraction=0.046, pad=0.03, extend="both")
        _style_colorbar(cbar)
        fig.tight_layout()
        if parameters:
            fig.subplots_adjust(right=0.86, bottom=0.32)
            _draw_parameter_table(fig.add_axes([0.07, 0.02, 0.50, 0.26]), parameters)
        else:
            fig.subplots_adjust(right=0.86)
        return fig
    fig = plt.figure()
    ax, ax_ns, ax_ew, cax, corner = _section_axes(fig, x_plot, y_plot)
    image = _draw_plan(
        ax, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        "", box, rings, geographic, alpha, sta_names=sta_names, equal_aspect=False,
        contours=contours, events_xy=events_xy, overlays=overlays,
    )
    _draw_midpoint_sections(ax, ax_ew, ax_ns, sections, vmin, vmax, alpha, xlabel, contours=contours)
    cbar = fig.colorbar(image, cax=cax, extend="both")
    _style_colorbar(cbar)
    fig.suptitle(title, fontsize=13, fontweight="bold")
    if parameters:
        _draw_parameter_table(corner, parameters)
    return fig


def render_plan_file(path_png, combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                     xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                     dpi=130, sections=None, contours=False, events_xy=None, overlays=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
        contours=contours, events_xy=events_xy, overlays=overlays,
    )
    fig.savefig(path_png, dpi=dpi, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)


def render_plan_bytes(combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
                      xlabel, ylabel, title, box, rings, geographic, alpha, sta_names=None,
                      dpi=1200, sections=None, contours=False, events_xy=None, overlays=None,
                      parameters=None):
    fig = _plan_figure(
        combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax, xlabel, ylabel,
        title, box, rings, geographic, alpha, sta_names=sta_names, sections=sections,
        contours=contours, events_xy=events_xy, overlays=overlays, parameters=parameters,
    )
    buffer = io.BytesIO()
    fig.savefig(buffer, dpi=dpi, format="png", bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)
    return buffer.getvalue()


def pack_mesh(triangles, iso_mw, vmin, vmax):
    span = max(float(vmax) - float(vmin), 1e-6)
    color = plt.get_cmap("jet")((float(iso_mw) - float(vmin)) / span)
    packed = {
        "empty": True,
        "iso_mw": float(iso_mw),
        "color": [float(color[0]), float(color[1]), float(color[2])],
        "x": [], "y": [], "z": [], "i": [], "j": [], "k": [],
    }
    if not triangles:
        return packed
    xyz = []
    lookup = {}
    faces = []
    for tri in triangles:
        ids = []
        for point in tri:
            key = (round(float(point[0]), 3), round(float(point[1]), 3), round(float(point[2]), 3))
            index = lookup.get(key)
            if index is None:
                index = len(xyz)
                lookup[key] = index
                xyz.append(key)
            ids.append(index)
        if len(set(ids)) < 3:
            continue
        faces.append(ids)
    packed.update({
        "empty": not faces,
        "x": [point[0] for point in xyz],
        "y": [point[1] for point in xyz],
        "z": [point[2] for point in xyz],
        "i": [face[0] for face in faces],
        "j": [face[1] for face in faces],
        "k": [face[2] for face in faces],
    })
    return packed


def _thin_polyline(points, limit=160):
    points = np.asarray(points, dtype=float)
    if len(points) <= limit:
        return points
    step = max(int(np.ceil((len(points) - 1) / float(limit - 1))), 1)
    kept = points[::step]
    if not np.allclose(kept[-1], points[-1]):
        kept = np.vstack([kept, points[-1]])
    return kept


def add_scene_overlay(mesh, stations_m, rings, zone, letter, names=None):
    """Add surface stations and the shapefile outline, in kilometres."""
    xy = np.asarray(stations_m, dtype=float)
    mesh["stations"] = {
        "x": [float(value) for value in xy[:, 0] / 1000.0],
        "y": [float(value) for value in xy[:, 1] / 1000.0],
    }
    if names is not None:
        mesh["names"] = [str(name) for name in names]
    lines = []
    for ring in rings or []:
        ring = np.asarray(ring, dtype=float)
        if ring.ndim != 2 or len(ring) < 2:
            continue
        east, north = latlon_to_utm(ring[:, 1], ring[:, 0], zone, letter)
        pts = _thin_polyline(np.column_stack([
            np.asarray(east, dtype=float) / 1000.0,
            np.asarray(north, dtype=float) / 1000.0,
        ]))
        lines.append({
            "x": [float(value) for value in pts[:, 0]],
            "y": [float(value) for value in pts[:, 1]],
        })
    mesh["boundary"] = lines
    return mesh


def _case_folder(run_id):
    token = str(run_id or "")
    if re.fullmatch(r"[0-9a-f]{12}", token) is None:
        raise ValueError("Unknown result.")
    folder = (RESULTS / token).resolve()
    if RESULTS.resolve() not in folder.parents or not (folder / "case.npz").is_file():
        raise ValueError("This result is no longer available. Run the case again.")
    return folder


def preview_table(payload):
    df = read_table(payload.get("csv_text", ""))
    zone = int(_num(payload, "utm_zone")) if "utm_zone" in payload else 13
    letter = str(payload.get("utm_letter") or "R")
    frame = station_frame(df, payload.get("coord_mode", "auto"), zone, letter)
    extent = {
        "east_min_m": float(np.min(frame["east"])),
        "east_max_m": float(np.max(frame["east"])),
        "north_min_m": float(np.min(frame["north"])),
        "north_max_m": float(np.max(frame["north"])),
        "lon_min": None if not np.isfinite(frame["lon"]).any() else float(np.nanmin(frame["lon"])),
        "lon_max": None if not np.isfinite(frame["lon"]).any() else float(np.nanmax(frame["lon"])),
        "lat_min": None if not np.isfinite(frame["lat"]).any() else float(np.nanmin(frame["lat"])),
        "lat_max": None if not np.isfinite(frame["lat"]).any() else float(np.nanmax(frame["lat"])),
    }
    return {
        "ok": True,
        "n_stations": int(len(frame["east"])),
        "coord_mode": frame["mode"],
        "columns": [str(c) for c in df.columns],
        "noise_columns": noise_columns(df),
        "extent": extent,
    }


def run_case(payload):
    df = read_table(payload.get("csv_text", ""))
    zone = int(_num(payload, "utm_zone"))
    letter = str(payload.get("utm_letter") or "R").strip().upper()[:1] or "R"
    frame = station_frame(df, payload.get("coord_mode", "auto"), zone, letter)
    aoi_mode = str(payload.get("aoi_mode") or "square").lower()
    clip = bool(payload.get("clip", True))
    notes = [f"Coordinates read as {frame['mode']}."]
    rings = None

    if aoi_mode.startswith("shape"):
        shp_path = write_shapefile(payload)
        copied = attach_sidecars(shp_path)
        if copied:
            notes.append(
                "The upload had only part of the shapefile. "
                "Added " + ", ".join(copied) + " from the project folder."
            )
        rings = load_aoi_rings(shp_path)
        if not np.isfinite(frame["lon"]).any():
            lon, lat = utm_to_latlon(frame["east"], frame["north"], zone, letter)
            frame["lon"] = lon
            frame["lat"] = lat
        inside = points_in_rings(frame["lon"], frame["lat"], rings)
        ring_lon = np.concatenate([ring[:, 0] for ring in rings])
        ring_lat = np.concatenate([ring[:, 1] for ring in rings])
        lon_min, lon_max = float(np.min(ring_lon)), float(np.max(ring_lon))
        lat_min, lat_max = float(np.min(ring_lat)), float(np.max(ring_lat))
        corners_e, corners_n = latlon_to_utm(
            [lat_min, lat_min, lat_max, lat_max],
            [lon_min, lon_max, lon_min, lon_max],
            zone, letter,
        )
        xmin, xmax = float(np.min(corners_e)), float(np.max(corners_e))
        ymin, ymax = float(np.min(corners_n)), float(np.max(corners_n))
        geographic = True
        notes.append(f"Area from shapefile {shp_path.name}.")
    elif aoi_mode == "latlon":
        lon_min = _num(payload, "lon_min")
        lon_max = _num(payload, "lon_max")
        lat_min = _num(payload, "lat_min")
        lat_max = _num(payload, "lat_max")
        if lon_min >= lon_max or lat_min >= lat_max:
            raise ValueError("Lat/lon box min must be less than max.")
        if not np.isfinite(frame["lon"]).any():
            lon, lat = utm_to_latlon(frame["east"], frame["north"], zone, letter)
            frame["lon"] = lon
            frame["lat"] = lat
        inside = (
            (frame["lon"] >= lon_min) & (frame["lon"] <= lon_max)
            & (frame["lat"] >= lat_min) & (frame["lat"] <= lat_max)
        )
        corners_e, corners_n = latlon_to_utm(
            [lat_min, lat_min, lat_max, lat_max],
            [lon_min, lon_max, lon_min, lon_max],
            zone, letter,
        )
        xmin, xmax = float(np.min(corners_e)), float(np.max(corners_e))
        ymin, ymax = float(np.min(corners_n)), float(np.max(corners_n))
        geographic = True
    else:
        scale = _unit_scale(payload.get("area_units", "km"))
        xmin = _num(payload, "east_min") * scale
        xmax = _num(payload, "east_max") * scale
        ymin = _num(payload, "north_min") * scale
        ymax = _num(payload, "north_max") * scale
        if xmin >= xmax or ymin >= ymax:
            raise ValueError("Area min must be less than max.")
        inside = (
            (frame["east"] >= xmin) & (frame["east"] <= xmax)
            & (frame["north"] >= ymin) & (frame["north"] <= ymax)
        )
        geographic = False
        lon_min = lat_min = lon_max = lat_max = None

    if clip:
        if not np.any(inside):
            raise ValueError(
                "No stations fall inside the area. Check the box, the units, "
                "and whether the file is lat/lon or easting/northing."
            )
        for key in ("east", "north", "lon", "lat", "names"):
            frame[key] = frame[key][inside]
        frame["df"] = frame["df"].iloc[np.flatnonzero(inside)].reset_index(drop=True)
        notes.append(f"{len(frame['east'])} stations inside the area.")
    else:
        notes.append(f"{len(frame['east'])} stations, area filter off.")

    u_dot = _num(payload, "u_dot")
    if u_dot <= 0:
        raise ValueError("Amplitude threshold u must be positive.")
    if str(payload.get("noise_mode")) == "column":
        column = payload.get("noise_column")
        if column not in frame["df"].columns:
            raise ValueError("Choose a noise column from the station file.")
        noise = pd.to_numeric(frame["df"][column], errors="coerce").to_numpy(dtype=float)
        missing = ~np.isfinite(noise) | (noise <= 0)
        noise = noise.copy()
        noise[missing] = u_dot
        notes.append(
            f"Noise from '{column}': {int(np.sum(~missing))} values, "
            f"{int(np.sum(missing))} replaced with {u_dot:.3e}."
        )
    else:
        noise = np.full(len(frame["east"]), u_dot)
        notes.append(f"Noise set to {u_dot:.3e} m/s for every station.")

    f_min = _num(payload, "f_min")
    f_max = _num(payload, "f_max")
    if f_min < 0 or f_max <= f_min:
        raise ValueError("Noise frequency max must be greater than the minimum.")
    vp = _num(payload, "Vp")
    vs = _num(payload, "Vs")
    rho = _num(payload, "rho")
    q_factor = _num(payload, "Q")
    k_stress = _num(payload, "k_stress")
    delta_sigma = _num(payload, "delta_sigma")
    depth_m = abs(_num(payload, "depth"))
    k_sta = int(_num(payload, "K"))
    spacing = _num(payload, "grid_spacing_m")
    vmin = _num(payload, "vmin")
    vmax = _num(payload, "vmax")
    view_mode = str(payload.get("view_mode") or "2d").lower()
    if view_mode not in ("2d", "3d"):
        view_mode = "2d"
    for name, value in (("Vp", vp), ("Vs", vs), ("rho", rho), ("Q", q_factor),
                        ("k", k_stress), ("stress drop", delta_sigma),
                        ("grid spacing", spacing)):
        if value <= 0:
            raise ValueError(f"{name} must be positive.")
    if k_sta < 1:
        raise ValueError("K must be at least 1.")
    if vmin >= vmax:
        raise ValueError("Color min must be less than color max.")

    cell_cap = 8000 if view_mode == "3d" else MAX_CELLS
    spacing, space_notes = limit_spacing(xmin, xmax, ymin, ymax, spacing, cell_cap)
    notes.extend(space_notes)
    x_axis = axis_nodes(xmin, xmax, spacing)
    y_axis = axis_nodes(ymin, ymax, spacing)
    stations = np.column_stack([frame["east"], frame["north"]])
    prefactor = mo_prefactor(noise, rho, vp, vs, q_factor, k_stress, delta_sigma)
    volume = None
    depths = np.array([depth_m], dtype=float)
    iso_mw = None
    if view_mode == "3d":
        depths, depth_notes = depth_nodes(
            _num(payload, "z_min"), _num(payload, "z_max"), _num(payload, "dz")
        )
        notes.extend(depth_notes)
        if not np.any(np.abs(depths - depth_m) <= 1.0):
            depths = np.sort(np.append(depths, depth_m))
        iso_mw = _num(payload, "iso_mw")
        volume = np.empty((len(depths), len(y_axis), len(x_axis)), dtype=float)
        for i_depth, z_value in enumerate(depths):
            volume[i_depth] = combined_mw(
                stations, float(z_value), x_axis, y_axis, k_sta, prefactor
            )
        depth_index = int(np.argmin(np.abs(depths - depth_m)))
        depth_m = float(depths[depth_index])
        combo = volume[depth_index]
        notes.append(
            f"3D volume: {len(depths)} depths from {depths[0]:.0f} m to {depths[-1]:.0f} m. "
            f"Isosurface at Mw {iso_mw:g}."
        )
    cross_sections = bool(payload.get("cross_sections")) and view_mode == "3d"
    if view_mode != "3d":
        combo = combined_mw(stations, depth_m, x_axis, y_axis, k_sta, prefactor)
    elif volume is None or len(depths) < 2:
        cross_sections = False
        if payload.get("cross_sections"):
            notes.append("Midpoint cross-sections need at least two depths.")
    elif cross_sections:
        notes.append("East–west and north–south sections are drawn through the middle of the area.")

    if geographic:
        xx, yy = np.meshgrid(x_axis, y_axis)
        lon_g, lat_g = utm_to_latlon(xx, yy, zone, letter)
        x_plot = lon_g.reshape(xx.shape)
        y_plot = lat_g.reshape(yy.shape)
        sta_x, sta_y = frame["lon"], frame["lat"]
        xlabel, ylabel = "Longitude", "Latitude"
        box = None if rings else np.array([
            [lon_min, lat_min], [lon_max, lat_min], [lon_max, lat_max],
            [lon_min, lat_max], [lon_min, lat_min],
        ], dtype=float)
        alpha = float(payload.get("overlay_alpha") or 0.55)
        alpha = min(max(alpha, 0.15), 0.95)
    else:
        xx, yy = np.meshgrid(x_axis / 1000.0, y_axis / 1000.0)
        x_plot, y_plot = xx, yy
        sta_x = frame["east"] / 1000.0
        sta_y = frame["north"] / 1000.0
        xlabel, ylabel = "Easting (km)", "Northing (km)"
        box = np.array([
            [xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax], [xmin, ymin],
        ], dtype=float) / 1000.0
        alpha = 1.0

    if rings is not None:
        xx_m, yy_m = np.meshgrid(x_axis, y_axis)
        lon_m, lat_m = utm_to_latlon(xx_m, yy_m, zone, letter)
        inside_cell = points_in_rings(lon_m.ravel(), lat_m.ravel(), rings).reshape(xx_m.shape)
        combo = np.where(inside_cell, combo, np.nan)
        if volume is not None:
            volume[:, ~inside_cell] = np.nan

    events = read_events(payload.get("events_csv"))
    contours = str(payload.get("map_style") or "fill").lower() == "contours"
    if len(events):
        notes.append(
            f"{len(events)} catalog events. Circle color uses the Mw scale; "
            "larger circles are larger magnitudes."
        )
    if contours:
        notes.append("Contour lines are drawn on the magnitude colors.")

    run_id = uuid.uuid4().hex[:12]
    folder = RESULTS / run_id
    folder.mkdir(parents=True, exist_ok=True)
    scene = {
        "stations": stations,
        "prefactor": prefactor,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "x_plot": np.asarray(x_plot, dtype=float),
        "y_plot": np.asarray(y_plot, dtype=float),
        "sta_x": np.asarray(sta_x, dtype=float),
        "sta_y": np.asarray(sta_y, dtype=float),
        "sta_names": np.asarray([str(name) for name in frame["names"]], dtype="U64"),
        "combo": np.asarray(combo, dtype=float),
        "depths": np.asarray(depths, dtype=float),
        "volume": np.asarray(volume, dtype=float) if volume is not None else np.zeros((0,), dtype=float),
        "box": np.asarray(box, dtype=float) if box is not None else np.zeros((0, 2), dtype=float),
        "events": np.asarray(events, dtype=float),
    }
    meta = {
        "xlabel": xlabel,
        "ylabel": ylabel,
        "k_sta": int(k_sta),
        "vmin": float(vmin),
        "vmax": float(vmax),
        "alpha": float(alpha),
        "geographic": bool(geographic),
        "view_mode": view_mode,
        "cross_sections": bool(cross_sections),
        "contours": bool(contours),
        "station_labels": _labels_on(payload),
        "utm_zone": int(zone),
        "utm_letter": letter,
        "rings": [] if not rings else [np.asarray(ring, dtype=float).tolist() for ring in rings],
        "overlays": _checked_layers(payload.get("shapefile_ids")),
        "parameters": {
            "Vp": float(vp),
            "Vs": float(vs),
            "Q": float(q_factor),
            "delta_sigma": float(delta_sigma),
            "rho": float(rho),
            "f_min": float(f_min),
            "f_max": float(f_max),
            "u_mean": float(np.mean(noise)),
        },
    }
    np.savez_compressed(folder / "case.npz", **scene)
    (folder / "case.json").write_text(json.dumps(meta), encoding="utf-8")
    mesh = None
    if view_mode == "3d":
        triangles = isosurface_triangles(
            volume, float(iso_mw), x_axis / 1000.0, y_axis / 1000.0, depths / 1000.0
        )
        mesh = pack_mesh(triangles, iso_mw, vmin, vmax)
        add_scene_overlay(
            mesh, stations, rings, zone, letter,
            frame["names"] if meta["station_labels"] else None,
        )
    plan_title = (
        f"Plan view\ndepth {depth_m / 1000:.1f} km, K={k_sta}"
        if view_mode == "3d"
        else f"Magnitude sensitivity\ndepth {depth_m / 1000:.1f} km, K={k_sta}"
    )
    sections = (
        _midpoint_sections(volume, depths, x_plot, y_plot, depth_m) if cross_sections else None
    )
    events_xy = _events_xy(events, geographic, zone, letter)
    render_plan_file(
        folder / "mw.png", combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
        xlabel, ylabel, plan_title, box, rings, geographic, alpha,
        sta_names=frame["names"] if meta["station_labels"] else None,
        sections=sections, contours=contours, events_xy=events_xy,
        overlays=_ready_overlays(meta),
    )

    finite_combo = combo[np.isfinite(combo)]
    if finite_combo.size == 0:
        raise ValueError("The magnitude grid is empty inside the area.")
    mw_at = []
    finite_cells = np.argwhere(np.isfinite(combo))
    for i_sta in range(len(stations)):
        ix = int(np.argmin(np.abs(x_axis - stations[i_sta, 0])))
        iy = int(np.argmin(np.abs(y_axis - stations[i_sta, 1])))
        if not np.isfinite(combo[iy, ix]) and finite_cells.size:
            dist2 = (finite_cells[:, 0] - iy) ** 2 + (finite_cells[:, 1] - ix) ** 2
            iy, ix = finite_cells[int(np.argmin(dist2))]
        mw_at.append(float(combo[iy, ix]))
    station_rows = []
    with (folder / "stations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["station", "easting_m", "northing_m", "longitude", "latitude", "u_m_s", "mw"])
        for i_sta, name in enumerate(frame["names"]):
            station_rows.append({
                "name": str(name),
                "noise": float(noise[i_sta]),
                "mw": mw_at[i_sta],
            })
            writer.writerow([
                name, frame["east"][i_sta], frame["north"][i_sta],
                frame["lon"][i_sta], frame["lat"][i_sta], noise[i_sta], mw_at[i_sta],
            ])

    notes.append(
        f"Plan depth {depth_m:.0f} m. Mw min {np.min(finite_combo):.2f}, "
        f"max {np.max(finite_combo):.2f}, median {np.median(finite_combo):.2f}."
    )
    return {
        "ok": True,
        "run_id": run_id,
        "mw_url": f"/results/{run_id}/mw.png",
        "plan_url": f"/results/{run_id}/mw.png",
        "stations_url": f"/results/{run_id}/stations.csv",
        "depth_m": float(depth_m),
        "depths": [float(value) for value in (depths if view_mode == "3d" else DEPTH_CHOICES)],
        "iso_mw": None if iso_mw is None else float(iso_mw),
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "mesh": mesh,
        "stats": {
            "n_stations": int(len(stations)),
            "nx": int(len(x_axis)),
            "ny": int(len(y_axis)),
            "mw_min": float(np.min(finite_combo)),
            "mw_max": float(np.max(finite_combo)),
            "mw_median": float(np.median(finite_combo)),
            "view_mode": view_mode,
            "n_depth": 0 if volume is None else int(volume.shape[0]),
        },
        "stations": station_rows,
        "log": "\n".join(notes),
    }


def update_view(payload):
    folder = _case_folder(payload.get("run_id"))
    stored = np.load(folder / "case.npz")
    stored = {key: np.array(stored[key]) for key in stored.files}
    meta = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    rings = [np.asarray(ring, dtype=float) for ring in (meta.get("rings") or [])]
    box = stored["box"]
    if box.size == 0:
        box = None
    depth_m = abs(float(payload.get("depth")))
    view_mode = meta["view_mode"]
    depths = np.asarray(stored["depths"], dtype=float)
    volume = np.asarray(stored["volume"], dtype=float)
    if view_mode == "3d" and volume.ndim == 3 and volume.size:
        depth_index = int(np.argmin(np.abs(depths - depth_m)))
        depth_m = float(depths[depth_index])
        combo = volume[depth_index]
    else:
        combo = combined_mw(
            stored["stations"], depth_m, stored["x_axis"], stored["y_axis"],
            int(meta["k_sta"]), stored["prefactor"],
        )
    combo, volume = _mask_outside_rings(
        combo, volume, stored["x_axis"], stored["y_axis"], rings,
        meta.get("utm_zone", 13), meta.get("utm_letter") or "R",
    )
    title = (
        f"Plan view\ndepth {depth_m / 1000:.1f} km, K={meta['k_sta']}"
        if view_mode == "3d"
        else f"Magnitude sensitivity\ndepth {depth_m / 1000:.1f} km, K={meta['k_sta']}"
    )
    names = _case_station_names(folder, stored) if _labels_on(payload, meta) else None
    sections = None
    if meta.get("cross_sections"):
        sections = _midpoint_sections(
            volume, depths, stored["x_plot"], stored["y_plot"], depth_m
        )
    events_xy = _events_xy(
        _stored_events(stored), meta.get("geographic"),
        meta.get("utm_zone", 13), meta.get("utm_letter") or "R",
    )
    render_plan_file(
        folder / "mw.png", combo, stored["x_plot"], stored["y_plot"],
        stored["sta_x"], stored["sta_y"], meta["vmin"], meta["vmax"],
        meta["xlabel"], meta["ylabel"], title, box, rings or None,
        meta["geographic"], meta["alpha"], sta_names=names, sections=sections,
        contours=bool(meta.get("contours")), events_xy=events_xy,
        overlays=_ready_overlays(meta),
    )
    mesh = None
    iso_mw = None
    if view_mode == "3d":
        iso_mw = float(payload.get("iso_mw"))
        triangles = isosurface_triangles(
            volume, iso_mw,
            stored["x_axis"] / 1000.0,
            stored["y_axis"] / 1000.0,
            depths / 1000.0,
        )
        mesh = pack_mesh(triangles, iso_mw, meta["vmin"], meta["vmax"])
        add_scene_overlay(
            mesh, stored["stations"], rings,
            int(meta.get("utm_zone", 13)), str(meta.get("utm_letter") or "R"),
            names,
        )
    finite = combo[np.isfinite(combo)]
    return {
        "ok": True,
        "run_id": folder.name,
        "plan_url": f"/results/{folder.name}/mw.png",
        "depth_m": float(depth_m),
        "depths": [float(value) for value in (depths if view_mode == "3d" else DEPTH_CHOICES)],
        "iso_mw": iso_mw,
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "mesh": mesh,
        "stats": {
            "view_mode": view_mode,
            "mw_min": None if finite.size == 0 else float(np.min(finite)),
            "mw_max": None if finite.size == 0 else float(np.max(finite)),
            "mw_median": None if finite.size == 0 else float(np.median(finite)),
        },
    }


def _stored_events(stored):
    if "events" not in stored:
        return np.zeros((0, 3), dtype=float)
    events = np.asarray(stored["events"], dtype=float)
    if events.ndim != 2 or events.shape[0] == 0 or events.shape[1] < 3:
        return np.zeros((0, 3), dtype=float)
    return events[:, :3]


def _case_station_names(folder, stored):
    """Names saved with the case, or the first column of the station table."""
    if "sta_names" in stored and len(stored["sta_names"]):
        return stored["sta_names"]
    table_path = folder / "stations.csv"
    if table_path.is_file():
        table = pd.read_csv(table_path)
        if len(table.columns) and len(table):
            return table.iloc[:, 0].astype(str).str.strip().to_numpy()
    return None


def _labels_on(payload, meta=None):
    """Station names are drawn unless the page turns them off."""
    if isinstance(payload, dict) and "station_labels" in payload:
        return bool(payload.get("station_labels"))
    if isinstance(meta, dict) and "station_labels" in meta:
        return bool(meta.get("station_labels"))
    return True


def figure_png(payload):
    """Plan view at 1200 dpi, with a north arrow and a kilometre scale."""
    folder = _case_folder(payload.get("run_id"))
    stored = np.load(folder / "case.npz")
    stored = {key: np.array(stored[key]) for key in stored.files}
    meta = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    rings = [np.asarray(ring, dtype=float) for ring in (meta.get("rings") or [])]
    box = stored["box"]
    if box.size == 0:
        box = None
    depth_m = abs(float(payload.get("depth") or 0.0))
    view_mode = meta["view_mode"]
    depths = np.asarray(stored["depths"], dtype=float)
    volume = np.asarray(stored["volume"], dtype=float)
    if view_mode == "3d" and volume.ndim == 3 and volume.size:
        depth_index = int(np.argmin(np.abs(depths - depth_m)))
        depth_m = float(depths[depth_index])
        combo = volume[depth_index]
    else:
        combo = combined_mw(
            stored["stations"], depth_m, stored["x_axis"], stored["y_axis"],
            int(meta["k_sta"]), stored["prefactor"],
        )
    combo, volume = _mask_outside_rings(
        combo, volume, stored["x_axis"], stored["y_axis"], rings,
        meta.get("utm_zone", 13), meta.get("utm_letter") or "R",
    )
    title = (
        f"Plan view\ndepth {depth_m / 1000:.1f} km, K={meta['k_sta']}"
        if view_mode == "3d"
        else f"Magnitude sensitivity\ndepth {depth_m / 1000:.1f} km, K={meta['k_sta']}"
    )
    names = _case_station_names(folder, stored) if _labels_on(payload, meta) else None
    sections = None
    if meta.get("cross_sections"):
        sections = _midpoint_sections(
            volume, depths, stored["x_plot"], stored["y_plot"], depth_m
        )
    events_xy = _events_xy(
        _stored_events(stored), meta.get("geographic"),
        meta.get("utm_zone", 13), meta.get("utm_letter") or "R",
    )
    png = render_plan_bytes(
        combo, stored["x_plot"], stored["y_plot"], stored["sta_x"], stored["sta_y"],
        meta["vmin"], meta["vmax"], meta["xlabel"], meta["ylabel"], title,
        box, rings or None, meta["geographic"], meta["alpha"], sta_names=names,
        dpi=1200, sections=sections, contours=bool(meta.get("contours")), events_xy=events_xy,
        overlays=_ready_overlays(meta), parameters=meta.get("parameters"),
    )
    return png, "magnitude_sensitivity_1200dpi.png"


def _xy_records(array):
    array = np.asarray(array, dtype=float)
    if array.size == 0:
        return []
    return [[round(float(x_value), 6), round(float(y_value), 6)] for x_value, y_value in array[:, :2]]


def _project_path():
    return RESULTS / "shapefile_project.json"


def _read_project():
    path = _project_path()
    if not path.is_file():
        return {"version": 1, "layers": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"version": 1, "layers": []}
    if not isinstance(data, dict) or not isinstance(data.get("layers"), list):
        return {"version": 1, "layers": []}
    data["version"] = 1
    return data


def _write_project(project):
    RESULTS.mkdir(parents=True, exist_ok=True)
    _project_path().write_text(json.dumps(project), encoding="utf-8")


def _project_public(project=None):
    if project is None:
        project = _read_project()
    return [
        {
            "id": item.get("id"),
            "label": item.get("label"),
            "color": item.get("color"),
            "on": bool(item.get("on")),
        }
        for item in (project.get("layers") or [])
    ]


def _overlay_public(meta):
    return [
        {"id": item.get("id"), "label": item.get("label"), "color": item.get("color")}
        for item in (meta.get("overlays") or [])
    ]


def _checked_layers(ids):
    """Layers whose checkbox is on. A list of ids updates those checkboxes."""
    project = _read_project()
    layers = list(project.get("layers") or [])
    if ids is not None:
        wanted = {str(item) for item in ids}
        for layer in layers:
            layer["on"] = str(layer.get("id")) in wanted
        project["layers"] = layers
        _write_project(project)
    return [layer for layer in layers if layer.get("on")]


def _sync_run(payload):
    """Copy the checked project layers onto the current map and redraw it."""
    folder = _case_folder(payload.get("run_id"))
    meta_path = folder / "case.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    meta["overlays"] = _checked_layers(None)
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    result = update_view(payload)
    result["project"] = _project_public()
    result["overlays"] = _overlay_public(meta)
    return result


def add_overlay(payload):
    """Store one shapefile in the project and, after a run, draw the checked layers."""
    label = str(payload.get("label") or "").strip()
    if not label:
        raise ValueError("Type a legend label for this shapefile.")
    label = label[:80]
    shp_path = write_shapefile(payload)
    attach_sidecars(shp_path)
    lines, points = load_overlay_geometries(shp_path)
    project = _read_project()
    layers = list(project.get("layers") or [])
    layers.append({
        "id": uuid.uuid4().hex[:8],
        "label": label,
        "color": _OVERLAY_COLORS[len(layers) % len(_OVERLAY_COLORS)],
        "on": True,
        "lines": [_xy_records(line) for line in lines],
        "points": _xy_records(points),
    })
    project["layers"] = layers
    _write_project(project)
    if not payload.get("run_id"):
        return {"ok": True, "project": _project_public(project)}
    return _sync_run(payload)


def remove_overlay(payload):
    token = str(payload.get("overlay_id") or payload.get("id") or "")
    project = _read_project()
    current = list(project.get("layers") or [])
    kept = [item for item in current if str(item.get("id")) != token]
    if len(kept) == len(current):
        raise ValueError("That shapefile is not in the project.")
    project["layers"] = kept
    _write_project(project)
    if not payload.get("run_id"):
        return {"ok": True, "project": _project_public(project)}
    return _sync_run(payload)


def apply_project(payload):
    """Remember which saved shapefiles are checked, and redraw a finished map."""
    _checked_layers(payload.get("ids") or [])
    if not payload.get("run_id"):
        return {"ok": True, "project": _project_public()}
    return _sync_run(payload)


def load_project(payload):
    raw = payload.get("project") if isinstance(payload.get("project"), dict) else payload
    layers = raw.get("layers") if isinstance(raw, dict) else None
    if not isinstance(layers, list):
        raise ValueError("This file is not a shapefile project.")
    cleaned = []
    for index, item in enumerate(layers):
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        color = str(item.get("color") or "")
        if not color.startswith("#"):
            color = _OVERLAY_COLORS[index % len(_OVERLAY_COLORS)]
        cleaned.append({
            "id": str(item.get("id") or uuid.uuid4().hex[:8])[:12],
            "label": label[:80],
            "color": color,
            "on": bool(item.get("on", True)),
            "lines": item.get("lines") or [],
            "points": item.get("points") or [],
        })
    project = {"version": 1, "layers": cleaned}
    _write_project(project)
    if not payload.get("run_id"):
        return {"ok": True, "project": _project_public(project)}
    return _sync_run(payload)


def project_file_bytes():
    body = json.dumps(_read_project(), indent=2).encode("utf-8")
    return body, "shapefile_project.json"


def _json_bytes(payload):
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status, body, content_type, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()

    def _json(self, status, payload):
        try:
            body = _json_bytes(payload)
        except Exception as exc:
            body = json.dumps({"ok": False, "error": "Could not encode the result: " + str(exc)}).encode("utf-8")
            status = 500
        self._send(status, body, "application/json; charset=utf-8")

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()

    def do_GET(self):
        try:
            path = urlparse(self.path).path
            if path in ("/", "/index.html"):
                self._send(200, HTML_PATH.read_bytes(), "text/html; charset=utf-8")
                return
            if path == "/api/health":
                self._json(200, {"ok": True})
                return
            if path == "/api/shapefile-project":
                self._json(200, {"ok": True, "project": _project_public()})
                return
            if path == "/api/shapefile-project/file":
                body, filename = project_file_bytes()
                self._send(200, body, "application/json; charset=utf-8", filename)
                return
            if path.startswith("/results/"):
                rel = path[len("/results/"):]
                target = (RESULTS / rel).resolve()
                if RESULTS.resolve() not in target.parents or not target.is_file():
                    self._json(404, {"ok": False, "error": "File not found."})
                    return
                kind = "text/csv" if target.suffix == ".csv" else "image/png"
                self._send(200, target.read_bytes(), kind)
                return
            self._json(404, {"ok": False, "error": "Unknown address."})
        except Exception as exc:
            traceback.print_exc()
            try:
                self._json(500, {"ok": False, "error": str(exc)})
            except Exception:
                pass

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length else b""
            payload = json.loads(raw.decode("utf-8"))
            with COMPUTE_LOCK:
                if path == "/api/preview":
                    result = preview_table(payload)
                elif path == "/api/run":
                    result = run_case(payload)
                elif path == "/api/view":
                    result = update_view(payload)
                elif path == "/api/figure":
                    png, filename = figure_png(payload)
                    self._send(200, png, "image/png", filename)
                    return
                elif path == "/api/overlay":
                    result = add_overlay(payload)
                elif path == "/api/overlay/remove":
                    result = remove_overlay(payload)
                elif path == "/api/shapefile-project/add":
                    result = add_overlay(payload)
                elif path == "/api/shapefile-project/remove":
                    result = remove_overlay(payload)
                elif path == "/api/shapefile-project/apply":
                    result = apply_project(payload)
                elif path == "/api/shapefile-project/load":
                    result = load_project(payload)
                else:
                    self._json(404, {"ok": False, "error": "Unknown address."})
                    return
            self._json(200, result)
        except Exception as exc:
            traceback.print_exc()
            try:
                self._json(400, {"ok": False, "error": str(exc)})
            except Exception:
                pass

    def log_message(self, fmt, *args):
        try:
            sys.stdout.write("[web] " + (fmt % args) + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def main():
    if not HTML_PATH.is_file():
        raise FileNotFoundError(f"Missing page file: {HTML_PATH}")
    RESULTS.mkdir(parents=True, exist_ok=True)
    server = None
    port = PORT
    for candidate in range(PORT, PORT + 10):
        try:
            server = QuietServer(("127.0.0.1", candidate), AppHandler)
            port = candidate
            break
        except OSError:
            continue
    if server is None:
        raise OSError(f"No free port from {PORT} to {PORT + 9}.")
    url = f"http://127.0.0.1:{port}/"
    sys.stdout.write("Magnitude sensitivity page: " + url + "\n")
    sys.stdout.write("Leave this window running. Press Ctrl+C to stop.\n")
    sys.stdout.flush()
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stdout.write("Stopped.\n")
        sys.stdout.flush()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
