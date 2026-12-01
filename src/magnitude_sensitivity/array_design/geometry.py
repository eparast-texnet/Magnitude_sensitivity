"""Design area in metres. Map mode uses a local equirectangular projection.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

from .grid import _num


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
