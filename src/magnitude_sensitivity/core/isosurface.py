"""Triangles of the surface where a magnitude volume equals one Mw.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

# Cube corners as (k, j, i) offsets, and the 12 cube edges between them.
_CORNERS = (
    (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
    (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
)
_EDGES = (
    (0, 1), (1, 2), (2, 3), (3, 0),
    (4, 5), (5, 6), (6, 7), (7, 4),
    (0, 4), (1, 5), (2, 6), (3, 7),
)


def _fan(pts):
    """Order one cell's crossing points around their plane and fan them into triangles."""
    pts = np.unique(np.asarray(pts, dtype=float), axis=0)
    if len(pts) < 3:
        return []
    center = pts.mean(axis=0)
    _, _, vh = np.linalg.svd(pts - center, full_matrices=False)
    normal = vh[-1]
    tangent = vh[0]
    bitangent = np.cross(normal, tangent)
    rel = pts - center
    order = np.argsort(np.arctan2(rel @ bitangent, rel @ tangent))
    pts = pts[order]
    return [(pts[0], pts[p], pts[p + 1]) for p in range(1, len(pts) - 1)]


def isosurface_triangles(volume, level, x_km, y_km, z_km):
    """Surface where the magnitude volume equals one Mw. Same extractor as the deterministic tool.

    The search for crossing cells and edge points runs on whole arrays; each
    crossing cell is then fanned exactly as before, in the same k, j, i order,
    so the triangles are identical to the cell-by-cell version.
    """
    volume = np.asarray(volume, dtype=float)
    nz, ny, nx = volume.shape
    if nz < 2 or ny < 2 or nx < 2:
        return []
    level = float(level)
    axes = (
        np.asarray(z_km, dtype=float),
        np.asarray(y_km, dtype=float),
        np.asarray(x_km, dtype=float),
    )
    values = [volume[ck:ck + nz - 1, cj:cj + ny - 1, ci:ci + nx - 1] for ck, cj, ci in _CORNERS]
    valid = np.ones(values[0].shape, dtype=bool)
    for corner in values:
        valid &= np.isfinite(corner)

    hits = []
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        for a, b in _EDGES:
            va, vb = values[a], values[b]
            hit = ((va - level) * (vb - level) < 0.0) | (va == level) | (vb == level)
            hit &= va != vb
            t = (level - va) / (vb - va)
            hit &= ~((t < 0.0) | (t > 1.0))
            hit &= valid
            hits.append(hit)
    count = np.zeros(valid.shape, dtype=np.int64)
    for hit in hits:
        count += hit
    kk, jj, ii = np.nonzero(count >= 3)
    if kk.size == 0:
        return []

    cell = (kk, jj, ii)
    edge_hit = np.stack([hit[cell] for hit in hits], axis=1)
    corner_vals = [corner[cell] for corner in values]
    corner_xyz = [
        [axes[2][ii + ci], axes[1][jj + cj], axes[0][kk + ck]] for ck, cj, ci in _CORNERS
    ]
    points = np.empty((kk.size, len(_EDGES), 3), dtype=float)
    with np.errstate(invalid="ignore", divide="ignore", over="ignore"):
        for e, (a, b) in enumerate(_EDGES):
            va, vb = corner_vals[a], corner_vals[b]
            t = (level - va) / (vb - va)
            for d in range(3):
                ca, cb = corner_xyz[a][d], corner_xyz[b][d]
                points[:, e, d] = ca + t * (cb - ca)

    triangles = []
    for n in range(kk.size):
        triangles.extend(_fan(points[n][edge_hit[n]]))
    return triangles
