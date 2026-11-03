# -*- coding: utf-8 -*-
"""
Standalone browser tool for the array-design stage.

The workflow follows the design half of the probabilistic magnitude-sensitivity
paper: weight the area with Gaussians, exclude masked zones, sample station
layouts with a minimum spacing, and rank them by azimuthal coverage.

After the layouts are drawn, Magnitude sensitivity runs the homogeneous
closed-form magnitude on every scenario. The map then shows one scenario
at a time, with Median (Mw) / Max (Mw) inside the area of interest.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.

Run this file and open the printed http://127.0.0.1 address.
"""

import base64
import json
import math
import socketserver
import struct
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import numpy as np
from scipy.special import lambertw

HERE = Path(__file__).resolve().parent
HTML_PATH = HERE / "array_design_web" / "index.html"
MENU_PATH = HERE / "array_design_web" / "menu.html"
V9_SCRIPT = HERE / "magnitude sensitivity.py"
PORT = 8775
V9_PORT = 8765
ISO_CHOICES = [-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4]
MAX_CELLS = 25000
MAX_ITERS = 200


class QuietServer(socketserver.TCPServer):
    allow_reuse_address = True


def _num(payload, key):
    value = payload.get(key)
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a number.") from exc


def axis_nodes(lo, hi, step):
    nodes = np.arange(float(lo), float(hi) + float(step) * 0.5, float(step))
    nodes = nodes[(nodes >= float(lo) - 1e-9) & (nodes <= float(hi) + 1e-6)]
    if nodes.size == 0 or nodes[-1] < float(hi) - 1e-3:
        nodes = np.append(nodes, float(hi))
    return nodes


def limit_spacing(xmin, xmax, ymin, ymax, spacing):
    spacing = max(float(spacing), 1e-3)
    notes = []
    coarsened = False
    while True:
        nx = max(int(round((xmax - xmin) / spacing)) + 1, 2)
        ny = max(int(round((ymax - ymin) / spacing)) + 1, 2)
        if nx * ny <= MAX_CELLS or spacing > max(xmax - xmin, ymax - ymin):
            if coarsened:
                notes.append(f"Grid spacing coarsened to {spacing:.0f} m ({nx} × {ny}).")
            return spacing, notes
        spacing *= 1.5
        coarsened = True


M_PER_DEG_LAT = 111132.0


def metres_per_deg_lon(lat):
    return 111320.0 * float(np.cos(np.radians(lat)))


def geometry_from_payload(payload):
    """Return the design area in metres, plus a converter back to map coordinates."""
    mode = str(payload.get("mode") or "xy")
    if mode == "map":
        west = _num(payload, "west")
        east = _num(payload, "east")
        south = _num(payload, "south")
        north = _num(payload, "north")
        if west >= east or south >= north:
            raise ValueError("On the map, west must be less than east and south less than north.")
        lat0 = 0.5 * (south + north)
        m_lon = metres_per_deg_lon(lat0)
        if m_lon < 1.0:
            raise ValueError("That latitude cannot be projected to metres.")

        def to_xy(lon, lat):
            return (float(lon) - west) * m_lon, (float(lat) - south) * M_PER_DEG_LAT

        def to_ll(x, y):
            return [
                float(south + float(y) / M_PER_DEG_LAT),
                float(west + float(x) / m_lon),
            ]

        weights = []
        for center in payload.get("weights") or []:
            x, y = to_xy(center["lon"], center["lat"])
            weights.append({
                "x": x, "y": y,
                "sigma": float(center["sigma"]),
                "amplitude": float(center["amplitude"]),
            })
        fixed = [np.array(to_xy(point[0], point[1]), dtype=float) for point in (payload.get("fixed") or [])]
        brushes, outlines = _overlays_in_metres(payload, to_xy)
        frame = {
            "mode": "map",
            "west": west, "east": east, "south": south, "north": north,
            "lat0": lat0, "m_per_deg_lon": m_lon,
            "to_ll": to_ll,
            "brushes": brushes,
            "aoi": outlines,
        }
        return 0.0, (east - west) * m_lon, 0.0, (north - south) * M_PER_DEG_LAT, weights, fixed, frame

    brushes, outlines = _overlays_in_metres(payload, None)
    fixed = [np.asarray(point, dtype=float) for point in (payload.get("fixed") or [])]
    frame = {"mode": "xy", "to_ll": None, "brushes": brushes, "aoi": outlines}
    return (
        _num(payload, "xmin"), _num(payload, "xmax"),
        _num(payload, "ymin"), _num(payload, "ymax"),
        payload.get("weights") or [], fixed, frame,
    )


def _point_metres(point, to_xy):
    if to_xy is None:
        return [float(point[0]), float(point[1])]
    return list(to_xy(point[0], point[1]))


def _overlays_in_metres(payload, to_xy):
    brushes = []
    for stroke in payload.get("brushes") or []:
        points = stroke.get("points") or []
        if not points:
            continue
        brushes.append({
            "points": [_point_metres(point, to_xy) for point in points],
            "radius": float(stroke.get("radius") or 0.0),
        })
    outlines = []
    for ring in payload.get("aoi") or []:
        if len(ring) >= 3:
            outlines.append([_point_metres(point, to_xy) for point in ring])
    return brushes, outlines


def points_in_polygon(xx, yy, polygon):
    polygon = np.asarray(polygon, dtype=float)
    x = xx.ravel()
    y = yy.ravel()
    inside = np.zeros(x.shape, dtype=bool)
    j = len(polygon) - 1
    for i in range(len(polygon)):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        crosses = (yi > y) != (yj > y)
        x_cross = (xj - xi) * (y - yi) / (yj - yi + 1e-30) + xi
        inside ^= crosses & (x < x_cross)
        j = i
    return inside.reshape(xx.shape)


def focus_mask(xx, yy, spec):
    """Grid points inside the focused circle or ellipse. A missing shape keeps every cell."""
    if not spec:
        return np.ones(xx.shape, dtype=bool)
    cx = float(spec.get("x"))
    cy = float(spec.get("y"))
    rx = float(spec.get("rx") or 0.0)
    ry = float(spec.get("ry") or 0.0)
    if rx <= 0 or ry <= 0:
        raise ValueError("The focused area radii must be positive.")
    rot = math.radians(float(spec.get("rotation") or 0.0))
    dx = xx - cx
    dy = yy - cy
    cosine = math.cos(rot)
    sine = math.sin(rot)
    xr = cosine * dx + sine * dy
    yr = -sine * dx + cosine * dy
    return (xr * xr) / (rx * rx) + (yr * yr) / (ry * ry) <= 1.0


def near_polyline(xx, yy, points, radius):
    """True where a grid point is within radius metres of the stroke."""
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or len(points) == 0 or radius <= 0:
        return np.zeros(xx.shape, dtype=bool)
    if len(points) == 1:
        return np.hypot(xx - points[0, 0], yy - points[0, 1]) <= radius
    near = np.zeros(xx.shape, dtype=bool)
    for start, end in zip(points[:-1], points[1:]):
        span = end - start
        length2 = float(span[0] * span[0] + span[1] * span[1])
        if length2 < 1e-12:
            near |= np.hypot(xx - start[0], yy - start[1]) <= radius
            continue
        along = ((xx - start[0]) * span[0] + (yy - start[1]) * span[1]) / length2
        np.clip(along, 0.0, 1.0, out=along)
        near |= np.hypot(xx - (start[0] + along * span[0]), yy - (start[1] + along * span[1])) <= radius
    return near


def weight_grid(xx, yy, centers):
    field = np.zeros(xx.shape, dtype=float)
    for center in centers:
        sigma = max(float(center["sigma"]), 1e-6)
        amplitude = float(center["amplitude"])
        if amplitude <= 0:
            raise ValueError("Each weight amplitude must be positive.")
        dx = xx - float(center["x"])
        dy = yy - float(center["y"])
        field += amplitude * np.exp(-(dx * dx + dy * dy) / (2.0 * sigma * sigma))
    return field


def azimuth_coverage(stations, center):
    """360 degrees minus the largest gap around the area center."""
    stations = np.asarray(stations, dtype=float)
    if len(stations) < 2:
        return 0.0
    azimuths = np.degrees(np.arctan2(stations[:, 1] - center[1], stations[:, 0] - center[0])) % 360.0
    azimuths = np.sort(azimuths)
    gaps = np.diff(np.append(azimuths, azimuths[0] + 360.0))
    return float(360.0 - np.max(gaps))


def sample_stations(pdf, xx, yy, n_new, min_distance, fixed, rng):
    flat = np.asarray(pdf, dtype=float).ravel()
    total = float(flat.sum())
    if total <= 0:
        raise ValueError("The weight map is empty. Add a weight or shrink the masked zones.")
    probability = flat / total
    chosen = [np.asarray(point, dtype=float) for point in fixed]
    attempts = 0
    limit = max(2000, n_new * 400)
    cells = np.arange(probability.size)
    while len(chosen) < len(fixed) + n_new and attempts < limit:
        attempts += 1
        index = int(rng.choice(cells, p=probability))
        iy, ix = np.unravel_index(index, pdf.shape)
        point = np.array([xx[iy, ix], yy[iy, ix]], dtype=float)
        if min_distance > 0 and any(
            float(np.hypot(point[0] - other[0], point[1] - other[1])) <= min_distance for other in chosen
        ):
            continue
        chosen.append(point)
    return np.vstack(chosen), attempts >= limit and len(chosen) < len(fixed) + n_new


def cells_near_stations(xx, yy, stations, min_distance):
    """Cells within the spacing of a station, plus the cell each station sits on."""
    blocked = np.zeros(xx.shape, dtype=bool)
    if len(stations) == 0:
        return blocked
    limit = float(min_distance)
    for station in stations:
        dist = np.hypot(xx - float(station[0]), yy - float(station[1]))
        if limit > 0:
            blocked |= dist <= limit
        blocked.ravel()[int(np.argmin(dist))] = True
    return blocked


def run_design(payload):
    xmin, xmax, ymin, ymax, centers, fixed, frame = geometry_from_payload(payload)
    if xmin >= xmax or ymin >= ymax:
        raise ValueError("Area min must be less than max.")
    spacing, notes = limit_spacing(xmin, xmax, ymin, ymax, _num(payload, "spacing"))
    x_axis = axis_nodes(xmin, xmax, spacing)
    y_axis = axis_nodes(ymin, ymax, spacing)
    xx, yy = np.meshgrid(x_axis, y_axis)

    if centers:
        field = weight_grid(xx, yy, centers)
        notes.append(f"{len(centers)} weighting centers.")
    else:
        field = np.ones(xx.shape, dtype=float)
        notes.append("No weighting centers: uniform weight outside the masks.")

    excluded = np.zeros(xx.shape, dtype=bool)
    outlines = frame.get("aoi") or []
    area = None
    if outlines:
        inside = np.zeros(xx.shape, dtype=bool)
        for ring in outlines:
            inside |= points_in_polygon(xx, yy, ring)
        if not np.any(inside):
            raise ValueError("The area outline does not cover the grid. Draw it inside the area, or upload the outline again.")
        excluded |= ~inside
        area = inside
        notes.append(f"Area outline keeps {int(np.sum(inside))} of {inside.size} grid cells.")
    brushes = frame.get("brushes") or []
    for stroke in brushes:
        if stroke["radius"] <= 0:
            raise ValueError("Brush thickness must be positive.")
        excluded |= near_polyline(xx, yy, stroke["points"], stroke["radius"])
    field = field.copy()
    field[excluded] = 0.0
    if brushes:
        notes.append(f"{len(brushes)} brush strokes. {int(np.sum(excluded))} grid cells excluded in total.")

    notes.append(f"{len(fixed)} fixed stations.")

    mass = float(field.sum())
    if mass <= 0:
        raise ValueError("Every grid cell is masked or has zero weight.")
    center = np.array([(field * xx).sum() / mass, (field * yy).sum() / mass], dtype=float)
    if frame["mode"] == "map":
        center_ll = frame["to_ll"](center[0], center[1])
        notes.append(
            f"Map area latitude {frame['south']:.2f} to {frame['north']:.2f}, "
            f"longitude {frame['west']:.2f} to {frame['east']:.2f}. "
            f"Positions are metres from the southwest corner."
        )
        notes.append(
            f"Azimuths are measured from the weight center "
            f"(latitude {center_ll[0]:.3f}, longitude {center_ll[1]:.3f})."
        )
    else:
        center_ll = None
        notes.append(
            f"Azimuths are measured from the weight center "
            f"({center[0]:.0f} m east, {center[1]:.0f} m north)."
        )

    n_new = int(_num(payload, "n_new"))
    min_distance = _num(payload, "min_distance")
    n_iter = int(_num(payload, "n_iter"))
    min_azimuth = _num(payload, "min_azimuth")
    if n_new < 0:
        raise ValueError("The number of new stations cannot be negative.")
    if n_new + len(fixed) < 2:
        raise ValueError("Azimuthal coverage needs at least two stations in total.")
    if min_distance < 0:
        raise ValueError("Minimum spacing cannot be negative.")
    if n_iter < 1:
        raise ValueError("Try at least one design.")
    if n_iter > MAX_ITERS:
        n_iter = MAX_ITERS
        notes.append(f"The number of designs was limited to {MAX_ITERS}.")

    sample_field = field
    if len(fixed):
        blocked = cells_near_stations(xx, yy, fixed, min_distance)
        sample_field = field.copy()
        sample_field[blocked] = 0.0
        notes.append(
            f"New stations stay at least {min_distance:.0f} m from each other and from the {len(fixed)} fixed stations. "
            f"{int(blocked.sum())} cells around fixed stations are closed."
        )
        if float(sample_field.sum()) <= 0:
            raise ValueError(
                "The minimum spacing around the fixed stations covers every weighted cell. "
                "Use a larger area or a smaller minimum spacing."
            )
    seed_text = str(payload.get("seed") or "").strip()
    rng = np.random.default_rng(int(float(seed_text)) if seed_text else None)
    designs = []
    short = 0
    for _ in range(n_iter):
        stations, failed = sample_stations(sample_field, xx, yy, n_new, min_distance, fixed, rng)
        if failed:
            short += 1
        coverage = azimuth_coverage(stations, center)
        record = {
            "stations": [[float(p[0]), float(p[1])] for p in stations],
            "n_fixed": int(len(fixed)),
            "azimuth": coverage,
            "meets_azimuth": bool(coverage + 1e-6 >= min_azimuth),
            "complete": not failed,
        }
        if frame["mode"] == "map":
            record["stations_ll"] = [frame["to_ll"](p[0], p[1]) for p in stations]
        designs.append(record)
    if short:
        notes.append(
            f"{short} designs could not place every new station at the requested spacing. "
            "Those designs contain fewer new stations."
        )

    best, _passing = _rank_designs(designs)
    meeting = sum(1 for design in designs if design["meets_azimuth"])
    notes.append(
        f"Best design {best + 1} has azimuthal coverage {designs[best]['azimuth']:.1f}°. "
        f"{meeting} of {n_iter} meet the {min_azimuth:.0f}° criterion."
    )
    if not designs[best]["complete"]:
        notes.append("No design placed every new station; the best one has fewer stations.")
    notes.append(
        "Designs are ranked by azimuthal coverage. "
        "Use Magnitude sensitivity to calculate Median (Mw) / Max (Mw) for every scenario."
    )
    peak = float(np.max(field)) or 1.0
    result = {
        "ok": True,
        "mode": frame["mode"],
        "x": [float(v) for v in x_axis],
        "y": [float(v) for v in y_axis],
        "weight": [[float(v) for v in row] for row in field],
        "weight_peak": peak,
        "center": [float(center[0]), float(center[1])],
        "designs": designs,
        "best": int(best),
        "log": "\n".join(notes),
    }
    if area is not None:
        # The outline marks where Median (Mw) / Max (Mw) are scored. Brushes only block stations.
        result["area"] = [[1 if v else 0 for v in row] for row in area]
    if frame["mode"] == "map":
        result["bounds"] = {
            "west": frame["west"], "east": frame["east"],
            "south": frame["south"], "north": frame["north"],
        }
        result["center_ll"] = center_ll
    return result


def _rank_designs(designs):
    """Best design index and the passing ones.

    Designs that placed every new station come first, then the widest azimuthal coverage.
    """
    order = sorted(
        range(len(designs)),
        key=lambda i: (bool(designs[i]["complete"]), designs[i]["azimuth"]),
        reverse=True,
    )
    passing = [i for i in order if designs[i]["complete"] and designs[i]["meets_azimuth"]]
    best = passing[0] if passing else order[0]
    return best, passing


_POLY_TYPES = {3, 5, 13, 15, 23, 25}


def _rings_from_record(body):
    if len(body) < 44:
        return []
    shape_type = struct.unpack("<i", body[:4])[0]
    if shape_type not in _POLY_TYPES:
        return []
    num_parts, num_points = struct.unpack("<ii", body[36:44])
    if num_parts < 1 or num_points < 4:
        return []
    part_end = 44 + 4 * num_parts
    point_end = part_end + num_points * 16
    if point_end > len(body):
        return []
    parts = struct.unpack("<" + "i" * num_parts, body[44:part_end])
    flat = np.frombuffer(body[part_end:point_end], dtype="<f8").reshape(num_points, 2).copy()
    breaks = list(parts) + [num_points]
    rings = []
    for start, stop in zip(breaks[:-1], breaks[1:]):
        part = flat[start:stop]
        if len(part) < 4:
            continue
        gap = float(np.hypot(part[0, 0] - part[-1, 0], part[0, 1] - part[-1, 1]))
        span = float(np.max(np.ptp(part, axis=0))) if len(part) else 0.0
        if gap > 0.0 and (span <= 0.0 or gap > 0.002 * span):
            continue
        if gap > 0.0:
            part = np.vstack([part, part[0]])
        rings.append(part)
    return rings


def read_shp_rings(data):
    if len(data) < 100 or struct.unpack(">i", data[:4])[0] != 9994:
        raise ValueError("That file is not a shapefile (.shp).")
    rings = []
    offset = 100
    while offset + 8 <= len(data):
        content_bytes = struct.unpack(">i", data[offset + 4:offset + 8])[0] * 2
        start = offset + 8
        end = start + content_bytes
        if content_bytes < 4 or end > len(data):
            break
        rings.extend(_rings_from_record(data[start:end]))
        offset = end
    if not rings:
        raise ValueError("The shapefile has no closed polygon outline.")
    return rings


def _thin_ring(ring, limit=700):
    ring = np.asarray(ring, dtype=float)
    if len(ring) <= limit:
        return ring
    step = max(int(np.ceil((len(ring) - 1) / float(limit - 1))), 1)
    thinned = ring[::step]
    if not np.allclose(thinned[0], thinned[-1]):
        thinned = np.vstack([thinned, ring[-1]])
    return thinned


def _as_lonlat(rings, prj_text):
    sample = np.vstack(rings)
    looks_geographic = float(np.nanmax(np.abs(sample[:, 0]))) <= 180.0 and float(np.nanmax(np.abs(sample[:, 1]))) <= 90.0
    if prj_text:
        try:
            from pyproj import CRS, Transformer
        except ImportError:
            if looks_geographic:
                return rings, True
            raise ValueError(
                "This shapefile uses a projected coordinate system. "
                "Run this page with a Python that has pyproj, or upload a shapefile in longitude and latitude."
            )
        crs = CRS.from_user_input(prj_text)
        if crs.is_geographic:
            return rings, True
        transformer = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        converted = []
        for ring in rings:
            lon, lat = transformer.transform(ring[:, 0], ring[:, 1])
            converted.append(np.column_stack([np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)]))
        return converted, True
    return rings, looks_geographic


def mo_prefactor(u_values, rho, vp, vs, q_factor, k_stress, delta_sigma):
    """Closed-form Mo/R^3, one value per station. Same algebra as the sensitivity page."""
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


def _display_stride(ny, nx, limit=8000):
    stride = 1
    while ((ny + stride - 1) // stride) * ((nx + stride - 1) // stride) > limit and stride < max(ny, nx):
        stride += 1
    return stride


def run_sensitivity(payload):
    x_axis = np.asarray(payload.get("x") or [], dtype=float)
    y_axis = np.asarray(payload.get("y") or [], dtype=float)
    weight = np.asarray(payload.get("weight") or [], dtype=float)
    if x_axis.size < 2 or y_axis.size < 2:
        raise ValueError("Run a design before the magnitude calculation.")
    if weight.shape != (y_axis.size, x_axis.size):
        raise ValueError("The weight grid does not match the design area.")
    designs = payload.get("designs") or []
    if not designs:
        raise ValueError("There are no scenarios to calculate.")
    u_value = _num(payload, "u")
    rho = _num(payload, "rho")
    vp = _num(payload, "vp")
    vs = _num(payload, "vs")
    q_factor = _num(payload, "q")
    k_stress = _num(payload, "k")
    delta_sigma = _num(payload, "stress")
    depth = _num(payload, "depth")
    k_sta = int(_num(payload, "k_sta"))
    for name, value in (
        ("Noise", u_value), ("Vp", vp), ("Vs", vs), ("Density", rho),
        ("Q", q_factor), ("k", k_stress), ("Stress drop", delta_sigma),
    ):
        if value <= 0:
            raise ValueError(f"{name} must be positive.")
    if depth < 0:
        raise ValueError("Depth cannot be negative.")
    if k_sta < 1:
        raise ValueError("K must be at least 1.")
    # Masks and weights place the stations. The colormap covers the whole design grid.
    # Median and maximum use only the area outline, and the focused circle or ellipse when one is set.
    xx, yy = np.meshgrid(x_axis, y_axis)
    inside = _scored_cells(xx, yy, payload, weight.shape)
    stats_only = bool(payload.get("stats_only"))
    stride = _display_stride(weight.shape[0], weight.shape[1])
    scenarios = []
    grids = []
    vmin = None
    vmax = None
    for index, design in enumerate(designs):
        stations = np.asarray(design.get("stations") or [], dtype=float)
        if stations.ndim != 2 or stations.shape[0] < 1 or stations.shape[1] < 2:
            raise ValueError(f"Scenario {index + 1} has no stations.")
        prefactor = mo_prefactor(
            np.full(len(stations), u_value), rho, vp, vs, q_factor, k_stress, delta_sigma
        )
        mw = combined_mw(stations, depth, x_axis, y_axis, k_sta, prefactor)
        values = mw[inside]
        values = values[np.isfinite(values)]
        if values.size == 0:
            raise ValueError(f"Scenario {index + 1} has no magnitudes on the design grid.")
        median = float(np.median(values))
        maximum = float(np.max(values))
        ratio = _safe_ratio(median, maximum)
        scenarios.append({
            "median": round(median, 3),
            "maximum": round(maximum, 3),
            "ratio": None if ratio is None else round(ratio, 3),
        })
        if stats_only:
            continue
        view = mw[::stride, ::stride]
        rows = []
        for j in range(view.shape[0]):
            row = []
            for i in range(view.shape[1]):
                if not np.isfinite(view[j, i]):
                    row.append(None)
                else:
                    value = float(view[j, i])
                    row.append(round(value, 3))
                    vmin = value if vmin is None else min(vmin, value)
                    vmax = value if vmax is None else max(vmax, value)
            rows.append(row)
        grids.append(rows)
    best = min(range(len(scenarios)), key=lambda index: _layout_key(scenarios[index]))
    if stats_only:
        # Focus changed after a run: fresh Median / Max on the full grid, without the maps.
        return {
            "ok": True,
            "scenarios": scenarios,
            "best": int(best),
            "cells": int(np.sum(inside)),
        }
    if vmin is None:
        vmin, vmax = 0.0, 1.0
    elif abs(vmax - vmin) < 1e-6:
        vmax = vmin + 1e-3
    return {
        "ok": True,
        "scenarios": scenarios,
        "grids": grids,
        "vmin": float(vmin),
        "vmax": float(vmax),
        "best": int(best),
        "depth": float(depth),
        "cells": int(np.sum(inside)),
        "view_x": [float(v) for v in x_axis[::stride]],
        "view_y": [float(v) for v in y_axis[::stride]],
    }


def _area_mask(payload, shape):
    """Grid cells inside the area outline. With no outline, every cell counts."""
    raw = payload.get("area")
    if raw is None or (hasattr(raw, "__len__") and len(raw) == 0):
        return np.ones(shape, dtype=bool)
    area = np.asarray(raw, dtype=float)
    if area.shape != tuple(shape):
        raise ValueError("The area outline does not match the design grid. Run the design again.")
    area = area > 0
    if not np.any(area):
        raise ValueError("The area outline does not cover any grid point. Run the design again.")
    return area


def _scored_cells(xx, yy, payload, shape):
    """Cells used for Median (Mw) / Max (Mw): inside the outline, and inside the focus when set."""
    area = _area_mask(payload, shape)
    focus = focus_mask(xx, yy, payload.get("focus"))
    if not np.any(focus):
        raise ValueError(
            "The focused area does not cover any grid point. Move it inside the design area or make it larger."
        )
    inside = focus & area
    if not np.any(inside):
        raise ValueError(
            "The focused area does not overlap the area outline. Move it inside the outline or make it larger."
        )
    return inside


def _grid_inputs(payload):
    x_axis = np.asarray(payload.get("x") or [], dtype=float)
    y_axis = np.asarray(payload.get("y") or [], dtype=float)
    weight = np.asarray(payload.get("weight") or [], dtype=float)
    if x_axis.size < 2 or y_axis.size < 2:
        raise ValueError("Run a design before this calculation.")
    if weight.shape != (y_axis.size, x_axis.size):
        raise ValueError("The weight grid does not match the design area.")
    stations = np.asarray(payload.get("stations") or [], dtype=float)
    if stations.ndim != 2 or stations.shape[0] < 1 or stations.shape[1] < 2:
        raise ValueError("This design has no stations.")
    area = _area_mask(payload, weight.shape)
    return x_axis, y_axis, weight, stations, area


def _physics_from(payload):
    values = {
        "u": _num(payload, "u"),
        "rho": _num(payload, "rho"),
        "vp": _num(payload, "vp"),
        "vs": _num(payload, "vs"),
        "q": _num(payload, "q"),
        "k": _num(payload, "k"),
        "stress": _num(payload, "stress"),
        "depth": _num(payload, "depth"),
        "k_sta": int(_num(payload, "k_sta")),
    }
    for name, key in (
        ("Noise", "u"), ("Vp", "vp"), ("Vs", "vs"), ("Density", "rho"),
        ("Q", "q"), ("k", "k"), ("Stress drop", "stress"),
    ):
        if values[key] <= 0:
            raise ValueError(f"{name} must be positive.")
    if values["depth"] < 0:
        raise ValueError("Depth cannot be negative.")
    if values["k_sta"] < 1:
        raise ValueError("K must be at least 1.")
    return values


def _prefactor_for(stations, physics):
    return mo_prefactor(
        np.full(len(stations), physics["u"]),
        physics["rho"], physics["vp"], physics["vs"], physics["q"], physics["k"], physics["stress"],
    )


def _safe_ratio(median, maximum):
    """Median/Max for display. Blank when the maximum is too close to zero to divide."""
    if not np.isfinite(median) or not np.isfinite(maximum) or abs(float(maximum)) < 0.05:
        return None
    return float(median) / float(maximum)


def _layout_key(stats):
    """Lower is better: the worst cell first, then the median.

    Median/Max is not a rank. Near zero it explodes, and a negative maximum
    makes a worse layout sort ahead of a better one.
    """
    return (float(stats["maximum"]), float(stats["median"]))


def _ratio_stats(stations, depth, x_axis, y_axis, inside, k_sta, prefactor):
    mw = combined_mw(stations, depth, x_axis, y_axis, k_sta, prefactor)
    values = mw[inside]
    values = values[np.isfinite(values)]
    if values.size == 0:
        return mw, None
    median = float(np.median(values))
    maximum = float(np.max(values))
    ratio = _safe_ratio(median, maximum)
    return mw, {"median": median, "maximum": maximum, "ratio": ratio}


def _better_layout(stats, best):
    if stats is None:
        return False
    if best is None:
        return True
    if stats["maximum"] < best["maximum"] - 1e-4:
        return True
    if abs(stats["maximum"] - best["maximum"]) <= 1e-4 and stats["median"] < best["median"] - 1e-4:
        return True
    return False


def _rows_from_mw(mw, inside):
    rows = []
    finite = []
    for j in range(mw.shape[0]):
        row = []
        for i in range(mw.shape[1]):
            if not inside[j, i] or not np.isfinite(mw[j, i]):
                row.append(None)
            else:
                value = round(float(mw[j, i]), 3)
                row.append(value)
                finite.append(value)
        rows.append(row)
    return rows, finite


def _stations_ll(payload, stations):
    if str(payload.get("mode") or "") != "map":
        return None
    try:
        south = float(payload["south"])
        west = float(payload["west"])
        north = float(payload["north"])
    except (KeyError, TypeError, ValueError):
        return None
    m_lon = metres_per_deg_lon(0.5 * (south + float(north)))
    if m_lon < 1.0:
        return None
    return [
        [float(south + float(point[1]) / M_PER_DEG_LAT), float(west + float(point[0]) / m_lon)]
        for point in stations
    ]


_jobs = {}
_job_lock = threading.Lock()
_job_seq = 0


def _set_job(job_id, **fields):
    with _job_lock:
        job = _jobs.get(job_id)
        if job is not None:
            job.update(fields)


def job_snapshot(job_id):
    with _job_lock:
        job = _jobs.get(str(job_id))
        if job is None:
            return {"ok": False, "state": "error", "error": "That optimization is no longer available. Start it again."}
        return dict(job)


def _sample_near(origin, radius, rng):
    """Uniform point inside a disk around the station's design location."""
    angle = float(rng.uniform(0.0, 2.0 * math.pi))
    distance = float(radius) * math.sqrt(float(rng.uniform(0.0, 1.0)))
    return np.array([
        float(origin[0]) + distance * math.cos(angle),
        float(origin[1]) + distance * math.sin(angle),
    ], dtype=float)


def _inside_axes(point, x_axis, y_axis):
    return (
        float(x_axis[0]) - 1e-6 <= float(point[0]) <= float(x_axis[-1]) + 1e-6
        and float(y_axis[0]) - 1e-6 <= float(point[1]) <= float(y_axis[-1]) + 1e-6
    )


def _on_open_ground(point, x_axis, y_axis, weight):
    """Inside the design grid and on a cell the outline and brush masks left open."""
    if not _inside_axes(point, x_axis, y_axis):
        return False
    if weight is None or np.size(weight) == 0:
        return True
    ix = int(np.argmin(np.abs(np.asarray(x_axis, dtype=float) - float(point[0]))))
    iy = int(np.argmin(np.abs(np.asarray(y_axis, dtype=float) - float(point[1]))))
    return float(weight[iy, ix]) > 0.0


def _optimize_worker(job_id, prep):
    try:
        stations0 = prep["stations"]
        move = prep["move"]
        physics = prep["physics"]
        min_distance = prep["min_distance"]
        x_axis = prep["x"]
        y_axis = prep["y"]
        inside = prep["inside"]
        weight = prep["weight"]
        stride = _display_stride(y_axis.size, x_axis.size, limit=2000)
        x_s = x_axis[::stride]
        y_s = y_axis[::stride]
        xx_s, yy_s = np.meshgrid(x_s, y_s)
        inside_s = focus_mask(xx_s, yy_s, prep.get("focus")) & prep["area"][::stride, ::stride]
        if not np.any(inside_s):
            inside_s = inside[::stride, ::stride]
        prefactor = _prefactor_for(stations0, physics)
        _, best_stats = _ratio_stats(
            stations0, physics["depth"], x_s, y_s, inside_s, physics["k_sta"], prefactor
        )
        best = stations0.copy()
        accepted = 0
        origins = {index: np.array(stations0[index], dtype=float) for index in move}
        radius = float(prep["radius"])
        rng = np.random.default_rng()
        total = prep["iterations"]
        for step in range(1, total + 1):
            picked = {}
            placed = True
            for index in move:
                found = None
                for _attempt in range(40):
                    point = _sample_near(origins[index], radius, rng)
                    if not _on_open_ground(point, x_axis, y_axis, weight):
                        continue
                    too_close = False
                    if min_distance > 0:
                        for other_index, other in enumerate(stations0):
                            if other_index in move:
                                continue
                            if float(np.hypot(point[0] - other[0], point[1] - other[1])) <= min_distance:
                                too_close = True
                                break
                        if not too_close:
                            for previous in picked.values():
                                if float(np.hypot(point[0] - previous[0], point[1] - previous[1])) <= min_distance:
                                    too_close = True
                                    break
                    if too_close:
                        continue
                    found = point
                    break
                if found is None:
                    placed = False
                    break
                picked[index] = found
            if not placed:
                _set_job(job_id, step=step, accepted=accepted)
                continue
            trial = best.copy()
            for index, point in picked.items():
                trial[index] = point
            _, stats = _ratio_stats(
                trial, physics["depth"], x_s, y_s, inside_s, physics["k_sta"], prefactor
            )
            if _better_layout(stats, best_stats):
                best = trial
                best_stats = stats
                accepted += 1
            ratio_now = None if best_stats is None else best_stats["ratio"]
            _set_job(job_id, step=step, accepted=accepted, ratio=None if ratio_now is None else round(float(ratio_now), 3))
        mw, full_stats = _ratio_stats(
            best, physics["depth"], x_axis, y_axis, inside, physics["k_sta"], prefactor
        )
        if full_stats is None:
            raise ValueError("The new layout has no magnitudes inside the area of interest.")
        display_stride = _display_stride(mw.shape[0], mw.shape[1])
        shown = np.ones(mw.shape, dtype=bool)
        rows, finite = _rows_from_mw(
            mw[::display_stride, ::display_stride], shown[::display_stride, ::display_stride]
        )
        vmin = min(finite) if finite else 0.0
        vmax = max(finite) if finite else 1.0
        if abs(vmax - vmin) < 1e-6:
            vmax = vmin + 1e-3
        stations_out = [[float(point[0]), float(point[1])] for point in best]
        _set_job(
            job_id,
            state="done",
            ok=True,
            step=total,
            accepted=accepted,
            improved=accepted > 0,
            radius=float(prep["radius"]),
            stations=stations_out,
            stations_ll=_stations_ll(prep["payload"], best),
            median=round(full_stats["median"], 3),
            maximum=round(full_stats["maximum"], 3),
            ratio=None if full_stats["ratio"] is None else round(full_stats["ratio"], 3),
            grid=rows,
            vmin=float(vmin),
            vmax=float(vmax),
            view_x=[float(v) for v in x_axis[::display_stride]],
            view_y=[float(v) for v in y_axis[::display_stride]],
        )
    except Exception as exc:
        traceback.print_exc()
        _set_job(job_id, state="error", ok=False, error=str(exc))


def start_optimize(payload):
    x_axis, y_axis, weight, stations, area = _grid_inputs(payload)
    xx, yy = np.meshgrid(x_axis, y_axis)
    inside = _scored_cells(xx, yy, payload, weight.shape)
    physics = _physics_from(payload)
    n_fixed = int(payload.get("n_fixed") or 0)
    move = [int(index) for index in (payload.get("move") or [])]
    if len(move) < 1 or len(move) > 2:
        raise ValueError("Choose 1 or 2 proposed stations.")
    if len(set(move)) != len(move):
        raise ValueError("Choose each station once.")
    if any(index < n_fixed or index >= len(stations) for index in move):
        raise ValueError("Only proposed stations can be moved. Fixed stations stay where they are.")
    iterations = int(_num(payload, "iterations"))
    if iterations < 1:
        raise ValueError("Use at least one iteration.")
    if iterations > 300:
        iterations = 300
    min_distance = _num(payload, "min_distance")
    if min_distance < 0:
        raise ValueError("Minimum spacing cannot be negative.")
    raw_radius = payload.get("radius")
    if raw_radius is None or str(raw_radius).strip() == "":
        step = float(np.median(np.diff(x_axis))) if x_axis.size > 1 else 1000.0
        radius = min_distance if min_distance > 0 else max(step, 1000.0)
    else:
        radius = float(raw_radius)
    if radius <= 0:
        raise ValueError("Search radius must be positive.")
    prepared = {
        "stations": stations.copy(),
        "move": move,
        "physics": physics,
        "min_distance": min_distance,
        "radius": float(radius),
        "x": x_axis,
        "y": y_axis,
        "weight": np.asarray(weight, dtype=float),
        "inside": inside,
        "area": area,
        "focus": payload.get("focus"),
        "iterations": iterations,
        "payload": {
            "mode": payload.get("mode"),
            "south": payload.get("south"),
            "west": payload.get("west"),
            "north": payload.get("north"),
        },
    }
    global _job_seq
    with _job_lock:
        _job_seq += 1
        job_id = str(_job_seq)
        _jobs[job_id] = {
            "ok": True, "state": "running", "step": 0, "total": iterations, "accepted": 0, "ratio": None,
        }
    threading.Thread(target=_optimize_worker, args=(job_id, prepared), daemon=True).start()
    return {"ok": True, "job": job_id, "total": iterations}


VOLUME_DEPTHS = np.arange(0.0, 10001.0, 1000.0)
_volume_lock = threading.Lock()
_volume_cache = {"key": None, "volume": None, "x_km": None, "y_km": None, "z_km": None, "stations": None}
_v9_proc = None


def _jet_rgb(fraction):
    value = float(np.clip(fraction, 0.0, 1.0))
    red = float(np.clip(1.5 - abs(4.0 * value - 3.0), 0.0, 1.0))
    green = float(np.clip(1.5 - abs(4.0 * value - 2.0), 0.0, 1.0))
    blue = float(np.clip(1.5 - abs(4.0 * value - 1.0), 0.0, 1.0))
    return [red, green, blue]


def isosurface_triangles(volume, level, x_km, y_km, z_km):
    """Surface where the magnitude volume equals one Mw. Same extractor as the deterministic tool."""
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
                    coords.append((float(x_km[i + ci]), float(y_km[j + cj]), float(z_km[k + ck])))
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


def pack_mesh(triangles, iso_mw, vmin, vmax):
    span = max(float(vmax) - float(vmin), 1e-6)
    packed = {
        "empty": True,
        "iso_mw": float(iso_mw),
        "color": _jet_rgb((float(iso_mw) - float(vmin)) / span),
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


def _volume_key(stations, physics, x_axis, y_axis):
    rounded = np.round(np.asarray(stations, dtype=float), 1)
    return json.dumps({
        "stations": rounded.tolist(),
        "u": physics["u"], "rho": physics["rho"], "vp": physics["vp"], "vs": physics["vs"],
        "q": physics["q"], "k": physics["k"], "stress": physics["stress"], "k_sta": physics["k_sta"],
        "x0": float(x_axis[0]), "x1": float(x_axis[-1]), "nx": int(x_axis.size),
        "y0": float(y_axis[0]), "y1": float(y_axis[-1]), "ny": int(y_axis.size),
    }, sort_keys=True)


def _health_url(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=0.4) as response:
            return response.status == 200
    except Exception:
        return False


def launch_deterministic():
    """Start the existing deterministic page, without changing that program."""
    for port in range(V9_PORT, V9_PORT + 10):
        if _health_url(port):
            return {"ok": True, "url": f"http://127.0.0.1:{port}/", "already": True}
    if not V9_SCRIPT.is_file():
        raise FileNotFoundError(f"Missing deterministic program: {V9_SCRIPT.name}")
    global _v9_proc
    if _v9_proc is None or _v9_proc.poll() is not None:
        _v9_proc = subprocess.Popen([sys.executable, str(V9_SCRIPT)], cwd=str(HERE))
    for _wait in range(50):
        time.sleep(0.3)
        for port in range(V9_PORT, V9_PORT + 10):
            if _health_url(port):
                return {"ok": True, "url": f"http://127.0.0.1:{port}/", "already": False}
    raise RuntimeError("The deterministic page did not start. Close any old window and try again.")


def run_volume(payload):
    x_axis, y_axis, _weight, stations, _inside = _grid_inputs(payload)
    physics = _physics_from(payload)
    stride = _display_stride(y_axis.size, x_axis.size, limit=8000)
    x_s = x_axis[::stride]
    y_s = y_axis[::stride]
    key = _volume_key(stations, physics, x_s, y_s)
    with _volume_lock:
        cached = _volume_cache["key"] == key
        volume = None if not cached else _volume_cache["volume"]
        x_km = None if not cached else _volume_cache["x_km"]
        y_km = None if not cached else _volume_cache["y_km"]
        z_km = None if not cached else _volume_cache["z_km"]
        station_xy = None if not cached else _volume_cache["stations"]
    if volume is None:
        prefactor = _prefactor_for(stations, physics)
        volume = np.empty((len(VOLUME_DEPTHS), y_s.size, x_s.size), dtype=float)
        for index, depth in enumerate(VOLUME_DEPTHS):
            volume[index] = combined_mw(
                stations, float(depth), x_s, y_s, physics["k_sta"], prefactor
            )
        x_km = np.asarray(x_s, dtype=float) / 1000.0
        y_km = np.asarray(y_s, dtype=float) / 1000.0
        z_km = np.asarray(VOLUME_DEPTHS, dtype=float) / 1000.0
        station_xy = np.asarray(stations, dtype=float) / 1000.0
        with _volume_lock:
            _volume_cache.update({
                "key": key, "volume": volume, "x_km": x_km, "y_km": y_km,
                "z_km": z_km, "stations": station_xy,
            })
    finite = volume[np.isfinite(volume)]
    if finite.size == 0:
        raise ValueError("The design grid has no magnitudes to draw.")
    vmin = float(np.min(finite))
    vmax = float(np.max(finite))
    if abs(vmax - vmin) < 1e-6:
        vmax = vmin + 1e-3
    choices = np.asarray(ISO_CHOICES, dtype=float)
    raw_iso = payload.get("iso_mw")
    if raw_iso is None or str(raw_iso).strip() == "":
        iso_mw = float(choices[int(np.argmin(np.abs(choices - float(np.median(finite)))))])
    else:
        iso_mw = float(raw_iso)
    triangles = isosurface_triangles(volume, iso_mw, x_km, y_km, z_km)
    mesh = pack_mesh(triangles, iso_mw, vmin, vmax)
    n_fixed = int(payload.get("n_fixed") or 0)
    names = []
    for index in range(len(station_xy)):
        if index < n_fixed:
            names.append(f"F{index + 1:02d}")
        else:
            names.append(f"S{index - n_fixed + 1:02d}")
    mesh["stations"] = {
        "x": [round(float(value), 3) for value in station_xy[:, 0]],
        "y": [round(float(value), 3) for value in station_xy[:, 1]],
    }
    mesh["names"] = names
    mesh["boundary"] = [{
        "x": [float(x_km[0]), float(x_km[-1]), float(x_km[-1]), float(x_km[0]), float(x_km[0])],
        "y": [float(y_km[0]), float(y_km[0]), float(y_km[-1]), float(y_km[-1]), float(y_km[0])],
    }]
    return {
        "ok": True,
        "mesh": mesh,
        "iso_mw": float(iso_mw),
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "vmin": round(vmin, 3),
        "vmax": round(vmax, 3),
    }


def read_uploaded_shapefile(payload):
    parts = payload.get("parts") or []
    shp = None
    prj = ""
    for item in parts:
        name = str(item.get("name") or "")
        raw = base64.b64decode(item.get("b64") or "")
        lower = name.lower()
        if lower.endswith(".shp"):
            shp = raw
        elif lower.endswith(".prj"):
            prj = raw.decode("utf-8", errors="replace")
    if shp is None:
        raise ValueError("Choose the .shp file. Add the .prj file too when the shapefile is not longitude and latitude.")
    rings, geographic = _as_lonlat(read_shp_rings(shp), prj)
    thinned = [_thin_ring(ring) for ring in rings]
    stacked = np.vstack(thinned)
    digits = 6 if geographic else 1
    encoded = [
        [[round(float(x), digits), round(float(y), digits)] for x, y in ring]
        for ring in thinned
    ]
    bounds = {
        "xmin": float(np.min(stacked[:, 0])),
        "xmax": float(np.max(stacked[:, 0])),
        "ymin": float(np.min(stacked[:, 1])),
        "ymax": float(np.max(stacked[:, 1])),
    }
    return {"ok": True, "geographic": bool(geographic), "rings": encoded, "bounds": bounds, "parts": len(encoded)}


def _json_bytes(payload):
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class AppHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _send(self, status, body, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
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
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ("/", "/menu", "/menu.html"):
                self._send(200, MENU_PATH.read_bytes(), "text/html; charset=utf-8")
                return
            if path in ("/design", "/index.html"):
                self._send(200, HTML_PATH.read_bytes(), "text/html; charset=utf-8")
                return
            if path == "/api/health":
                self._json(200, {"ok": True})
                return
            if path == "/api/job":
                job_id = (parse_qs(parsed.query).get("id") or [""])[0]
                self._json(200, job_snapshot(job_id))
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
            if path == "/api/launch-deterministic":
                self._json(200, launch_deterministic())
                return
            payload = json.loads(raw.decode("utf-8") or "{}")
            if path == "/api/run":
                self._json(200, run_design(payload))
                return
            if path == "/api/shapefile":
                self._json(200, read_uploaded_shapefile(payload))
                return
            if path == "/api/sensitivity":
                self._json(200, run_sensitivity(payload))
                return
            if path == "/api/optimize":
                self._json(200, start_optimize(payload))
                return
            if path == "/api/volume":
                self._json(200, run_volume(payload))
                return
            self._json(404, {"ok": False, "error": "Unknown address."})
        except Exception as exc:
            traceback.print_exc()
            try:
                self._json(400, {"ok": False, "error": str(exc)})
            except Exception:
                pass

    def log_message(self, fmt, *args):
        try:
            sys.stdout.write("[design] " + (fmt % args) + "\n")
            sys.stdout.flush()
        except Exception:
            pass


def main():
    if not HTML_PATH.is_file():
        raise FileNotFoundError(f"Missing page file: {HTML_PATH}")
    if not MENU_PATH.is_file():
        raise FileNotFoundError(f"Missing page file: {MENU_PATH}")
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
    sys.stdout.write("Open this address and choose a workflow: " + url + "\n")
    sys.stdout.write("Leave this window running. Press Ctrl+C to stop.\n")
    sys.stdout.flush()
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.stdout.write("\nStopped.\n")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
