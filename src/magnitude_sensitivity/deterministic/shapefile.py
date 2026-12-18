"""Area outlines from an uploaded shapefile, as closed longitude/latitude rings.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import struct

import numpy as np
from matplotlib.path import Path as MplPath

from .coords import utm_to_latlon


_POLY_TYPES = {3, 5, 13, 15, 23, 25}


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


def _uploaded_parts(parts):
    """{lower-case file name: bytes}, the .shp name and the .prj text of an upload.

    `parts` is a list of {"name", "b64"}. Only the uploaded files are used.
    """
    import base64
    from pathlib import PurePath

    files = {}
    shp_name = None
    for item in parts or []:
        name = PurePath(str(item.get("name") or "").replace("\\", "/")).name
        if not name or name.startswith("."):
            continue
        files[name.lower()] = base64.b64decode(item.get("b64") or "")
        if name.lower().endswith(".shp"):
            shp_name = name
    if not files:
        raise ValueError("Upload the shapefile parts: .shp, .shx, .dbf, and .prj.")
    if shp_name is None:
        raise ValueError("The upload needs a .shp file, plus .shx, .dbf, and .prj.")
    prj = files.get(shp_name.lower()[:-4] + ".prj")
    prj_text = prj.decode("utf-8", errors="replace") if prj is not None else ""
    return files, shp_name, prj_text


def rings_from_upload(parts):
    """Closed outline rings in longitude and latitude from uploaded shapefile parts.

    `parts` is a list of {"name", "b64"}. Only the uploaded files are used.
    Returns the rings and the .shp file name.
    """
    files, shp_name, prj_text = _uploaded_parts(parts)
    rings = _rings_from_shp_bytes(files[shp_name.lower()])
    if not rings:
        raise ValueError(
            "Shapefile has no closed polygon or polyline boundaries. "
            "Each part needs to be a closed loop."
        )
    return _reproject_rings_to_lonlat(rings, prj_text), shp_name


_POINT_TYPES = {1, 11, 21}
_MULTIPOINT_TYPES = {8, 18, 28}


def _geometries_from_shp_bytes(data):
    """Every line (open or closed, polygon edges included) and point of a .shp file."""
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
            points.append(struct.unpack("<dd", body[4:20]))
        elif shape_type in _MULTIPOINT_TYPES and len(body) >= 40:
            count = struct.unpack("<i", body[36:40])[0]
            stop = 40 + count * 16
            if 0 < count and stop <= len(body):
                points.extend(np.frombuffer(body[40:stop], dtype="<f8").reshape(count, 2).tolist())
        elif shape_type in _POLY_TYPES and len(body) >= 44:
            num_parts, num_points = struct.unpack("<ii", body[36:44])
            part_end = 44 + 4 * num_parts
            point_end = part_end + num_points * 16
            if num_parts < 1 or num_points < 2 or point_end > len(body):
                continue
            parts = struct.unpack("<" + "i" * num_parts, body[44:part_end])
            flat = np.frombuffer(body[part_end:point_end], dtype="<f8").reshape(num_points, 2).copy()
            breaks = list(parts) + [num_points]
            for begin, stop in zip(breaks[:-1], breaks[1:]):
                if stop - begin >= 2:
                    lines.append(flat[begin:stop])
    points = np.asarray(points, dtype=float).reshape(-1, 2)
    finite = np.all(np.isfinite(points), axis=1)
    lines = [line for line in lines if np.all(np.isfinite(line))]
    return lines, points[finite]


def geometries_from_upload(parts):
    """Lines and points in longitude and latitude from uploaded shapefile parts, and the .shp name.

    Used for map layers drawn on top of the magnitude map, so open lines and
    points are kept (the area outline needs closed rings instead).
    """
    files, shp_name, prj_text = _uploaded_parts(parts)
    lines, points = _geometries_from_shp_bytes(files[shp_name.lower()])
    if not lines and not len(points):
        raise ValueError("The shapefile has no lines, polygons or points to draw.")
    if lines:
        lines = _reproject_rings_to_lonlat(lines, prj_text)
    if len(points):
        points = _reproject_rings_to_lonlat([points], prj_text)[0]
    return lines, points, shp_name
