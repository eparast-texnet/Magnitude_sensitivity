"""Grid axes, spacing limits and depth levels for the deterministic tool.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

MAX_CELLS = 30000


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
