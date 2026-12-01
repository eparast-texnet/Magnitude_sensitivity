"""Area outline from an uploaded shapefile for the array-design map.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import base64
import struct

import numpy as np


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
