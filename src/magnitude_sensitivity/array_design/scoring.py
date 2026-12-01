"""Shared inputs and layout scoring: Median (Mw) / Max (Mw) inside the scored cells.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

from ..core.physics import combined_mw, mo_prefactor
from .grid import _num
from .masks import _area_mask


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
