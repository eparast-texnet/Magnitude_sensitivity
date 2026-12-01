"""3D scene pieces: midpoint sections, the packed isosurface mesh, stations and outline.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .coords import latlon_to_utm


def _midpoint_sections(volume, depths, x_plot, y_plot, plan_depth_m):
    """East–west and north–south slices through the middle of the volume."""
    volume = np.asarray(volume, dtype=float)
    depths = np.asarray(depths, dtype=float)
    if volume.ndim != 3 or volume.shape[0] < 2 or volume.shape[0] != len(depths):
        return None
    order = np.argsort(np.abs(depths))
    z_km = np.abs(depths[order]) / 1000.0
    ordered = volume[order]
    x_grid = np.asarray(x_plot, dtype=float)
    y_grid = np.asarray(y_plot, dtype=float)
    if x_grid.ndim != 2 or y_grid.shape != x_grid.shape:
        return None
    if ordered.shape[1:] != x_grid.shape:
        return None
    x_vals = x_grid[x_grid.shape[0] // 2, :]
    y_vals = y_grid[:, y_grid.shape[1] // 2]
    ix = int(np.argmin(np.abs(x_vals - 0.5 * (x_vals[0] + x_vals[-1]))))
    iy = int(np.argmin(np.abs(y_vals - 0.5 * (y_vals[0] + y_vals[-1]))))
    return {
        "z_km": z_km,
        "x_line": x_grid[iy, :],
        "y_line": y_grid[:, ix],
        "ew": ordered[:, iy, :],
        "ns": ordered[:, :, ix],
        "x_cut": float(x_grid[iy, ix]),
        "y_cut": float(y_grid[iy, ix]),
        "plan_depth_km": abs(float(plan_depth_m)) / 1000.0,
    }


def pack_mesh(triangles, iso_mw, vmin, vmax):
    span = max(float(vmax) - float(vmin), 1e-6)
    color = plt.get_cmap("jet")((float(iso_mw) - float(vmin)) / span)
    packed = {
        "empty": True,
        "iso_mw": float(iso_mw),
        "color": [float(color[0]), float(color[1]), float(color[2])],
        "x": [], "y": [], "z": [], "i": [], "j": [], "k": [],
    }
    if not triangles:
        return packed
    xyz = []
    lookup = {}
    faces = []
    for tri in triangles:
        ids = []
        for point in tri:
            key = (round(float(point[0]), 3), round(float(point[1]), 3), round(float(point[2]), 3))
            index = lookup.get(key)
            if index is None:
                index = len(xyz)
                lookup[key] = index
                xyz.append(key)
            ids.append(index)
        if len(set(ids)) < 3:
            continue
        faces.append(ids)
    packed.update({
        "empty": not faces,
        "x": [point[0] for point in xyz],
        "y": [point[1] for point in xyz],
        "z": [point[2] for point in xyz],
        "i": [face[0] for face in faces],
        "j": [face[1] for face in faces],
        "k": [face[2] for face in faces],
    })
    return packed


def _thin_polyline(points, limit=160):
    points = np.asarray(points, dtype=float)
    if len(points) <= limit:
        return points
    step = max(int(np.ceil((len(points) - 1) / float(limit - 1))), 1)
    kept = points[::step]
    if not np.allclose(kept[-1], points[-1]):
        kept = np.vstack([kept, points[-1]])
    return kept


def add_scene_overlay(mesh, stations_m, rings, zone, letter, names=None):
    """Add surface stations and the shapefile outline, in kilometres."""
    xy = np.asarray(stations_m, dtype=float)
    mesh["stations"] = {
        "x": [float(value) for value in xy[:, 0] / 1000.0],
        "y": [float(value) for value in xy[:, 1] / 1000.0],
    }
    if names is not None:
        mesh["names"] = [str(name) for name in names]
    lines = []
    for ring in rings or []:
        ring = np.asarray(ring, dtype=float)
        if ring.ndim != 2 or len(ring) < 2:
            continue
        east, north = latlon_to_utm(ring[:, 1], ring[:, 0], zone, letter)
        pts = _thin_polyline(np.column_stack([
            np.asarray(east, dtype=float) / 1000.0,
            np.asarray(north, dtype=float) / 1000.0,
        ]))
        lines.append({
            "x": [float(value) for value in pts[:, 0]],
            "y": [float(value) for value in pts[:, 1]],
        })
    mesh["boundary"] = lines
    return mesh
