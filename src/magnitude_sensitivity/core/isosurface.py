"""Triangles of the surface where a magnitude volume equals one Mw.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np


def isosurface_triangles(volume, level, x_km, y_km, z_km):
    """Surface where the magnitude volume equals one Mw. Same extractor as the deterministic tool."""
    nz, ny, nx = volume.shape
    corners = (
        (0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
        (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1),
    )
    edges = (
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    )
    triangles = []
    for k in range(nz - 1):
        for j in range(ny - 1):
            for i in range(nx - 1):
                vals = []
                coords = []
                missing = False
                for ck, cj, ci in corners:
                    value = volume[k + ck, j + cj, i + ci]
                    if not np.isfinite(value):
                        missing = True
                        break
                    vals.append(float(value))
                    coords.append((float(x_km[i + ci]), float(y_km[j + cj]), float(z_km[k + ck])))
                if missing:
                    continue
                pts = []
                for a, b in edges:
                    va, vb = vals[a], vals[b]
                    if (va - level) * (vb - level) < 0.0 or va == level or vb == level:
                        if va == vb:
                            continue
                        t = (level - va) / (vb - va)
                        if t < 0.0 or t > 1.0:
                            continue
                        ca, cb = coords[a], coords[b]
                        pts.append(tuple(ca[d] + t * (cb[d] - ca[d]) for d in range(3)))
                if len(pts) < 3:
                    continue
                pts = np.unique(np.asarray(pts, dtype=float), axis=0)
                if len(pts) < 3:
                    continue
                center = pts.mean(axis=0)
                _, _, vh = np.linalg.svd(pts - center, full_matrices=False)
                normal = vh[-1]
                tangent = vh[0]
                bitangent = np.cross(normal, tangent)
                rel = pts - center
                order = np.argsort(np.arctan2(rel @ bitangent, rel @ tangent))
                pts = pts[order]
                for p in range(1, len(pts) - 1):
                    triangles.append((pts[0], pts[p], pts[p + 1]))
    return triangles
