"""Grid masks: area outline, focused ellipse, brush strokes, station spacing, scored cells.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import math

import numpy as np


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
