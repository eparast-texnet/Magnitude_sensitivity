"""3D scene pieces: midpoint sections, the packed isosurface mesh, stations and outline.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from .coords import latlon_to_utm, utm_to_latlon

# Longitude/latitude sent to the 3D map view: 6 decimals is about 0.1 m.
_LL_DECIMALS = 6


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


def _lonlat_of_km(x_km, y_km, zone, letter):
    """UTM kilometres to rounded longitude/latitude lists, with the tool's own converter."""
    x_km = np.asarray(x_km, dtype=float)
    if x_km.size == 0:
        return {"lon": [], "lat": []}
    lon, lat = utm_to_latlon(x_km * 1000.0, np.asarray(y_km, dtype=float) * 1000.0, zone, letter)
    return {
        "lon": [round(float(value), _LL_DECIMALS) for value in lon],
        "lat": [round(float(value), _LL_DECIMALS) for value in lat],
    }


def mesh_lonlat(mesh, zone, letter):
    """Longitude/latitude of a packed mesh's vertices, in the order of mesh x/y."""
    return _lonlat_of_km(mesh["x"], mesh["y"], zone, letter)


def scene_geo(mesh, zone, letter):
    """Longitude/latitude of everything in the 3D scene (mesh, stations, outline).

    Sent next to the mesh, not inside it, so the mesh stays as the original scripts made it.
    """
    stations = mesh.get("stations") or {"x": [], "y": []}
    return {
        "mesh": mesh_lonlat(mesh, zone, letter),
        "stations": _lonlat_of_km(stations["x"], stations["y"], zone, letter),
        "boundary": [_lonlat_of_km(ring["x"], ring["y"], zone, letter) for ring in mesh.get("boundary") or []],
    }
