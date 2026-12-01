"""Grid axes, spacing limit and display thinning for the array-design tool.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import math

import numpy as np

MAX_CELLS = 25000
MAX_ITERS = 200


def _num(payload, key):
    value = payload.get(key)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a number.") from exc
    if not math.isfinite(number):
        raise ValueError(f"{key} must be a finite number.")
    return number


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


def _display_stride(ny, nx, limit=8000):
    stride = 1
    while ((ny + stride - 1) // stride) * ((nx + stride - 1) // stride) > limit and stride < max(ny, nx):
        stride += 1
    return stride
