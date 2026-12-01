"""Magnitude sensitivity of every design scenario on the design grid.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

from ..core.physics import combined_mw, mo_prefactor
from .grid import _display_stride, _num
from .masks import _scored_cells
from .scoring import _layout_key, _safe_ratio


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
