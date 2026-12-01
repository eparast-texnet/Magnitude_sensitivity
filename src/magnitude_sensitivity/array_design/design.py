"""Design stage: weight the area, sample station layouts, rank them by azimuthal coverage.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

from .geometry import geometry_from_payload
from .grid import MAX_ITERS, _num, axis_nodes, limit_spacing
from .masks import cells_near_stations, near_polyline, points_in_polygon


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
    if not np.all(np.isfinite(probability)) or np.any(probability < 0):
        raise ValueError("The weight map has values that are not valid weights.")
    # One draw is rng.random() looked up in the cumulative distribution. That is
    # what rng.choice(cells, p=probability) does internally (same draws, same
    # cells), but the cumulative sum is built once instead of on every attempt.
    cdf = probability.cumsum()
    cdf /= cdf[-1]
    chosen = [np.asarray(point, dtype=float) for point in fixed]
    # Easting and northing of every chosen station, for the spacing check in one call.
    placed_x = np.empty(len(fixed) + n_new, dtype=float)
    placed_y = np.empty(len(fixed) + n_new, dtype=float)
    for n, point in enumerate(chosen):
        placed_x[n] = point[0]
        placed_y[n] = point[1]
    attempts = 0
    limit = max(2000, n_new * 400)
    while len(chosen) < len(fixed) + n_new and attempts < limit:
        attempts += 1
        index = int(cdf.searchsorted(rng.random(), side="right"))
        iy, ix = np.unravel_index(index, pdf.shape)
        point = np.array([xx[iy, ix], yy[iy, ix]], dtype=float)
        n = len(chosen)
        if min_distance > 0 and n and np.any(
            np.hypot(point[0] - placed_x[:n], point[1] - placed_y[:n]) <= min_distance
        ):
            continue
        placed_x[n] = point[0]
        placed_y[n] = point[1]
        chosen.append(point)
    return np.vstack(chosen), attempts >= limit and len(chosen) < len(fixed) + n_new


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
