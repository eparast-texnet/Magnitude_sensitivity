"""3D magnitude volume and isosurface for one design.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import json
import threading

import numpy as np

from ..core.isosurface import isosurface_triangles
from ..core.physics import combined_mw
from .grid import _display_stride
from .scoring import _grid_inputs, _physics_from, _prefactor_for

ISO_CHOICES = [-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4]


VOLUME_DEPTHS = np.arange(0.0, 10001.0, 1000.0)
_volume_lock = threading.Lock()
_volume_cache = {"key": None, "volume": None, "x_km": None, "y_km": None, "z_km": None, "stations": None}


def _jet_rgb(fraction):
    value = float(np.clip(fraction, 0.0, 1.0))
    red = float(np.clip(1.5 - abs(4.0 * value - 3.0), 0.0, 1.0))
    green = float(np.clip(1.5 - abs(4.0 * value - 2.0), 0.0, 1.0))
    blue = float(np.clip(1.5 - abs(4.0 * value - 1.0), 0.0, 1.0))
    return [red, green, blue]


def pack_mesh(triangles, iso_mw, vmin, vmax):
    span = max(float(vmax) - float(vmin), 1e-6)
    packed = {
        "empty": True,
        "iso_mw": float(iso_mw),
        "color": _jet_rgb((float(iso_mw) - float(vmin)) / span),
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


def _volume_key(stations, physics, x_axis, y_axis):
    rounded = np.round(np.asarray(stations, dtype=float), 1)
    return json.dumps({
        "stations": rounded.tolist(),
        "u": physics["u"], "rho": physics["rho"], "vp": physics["vp"], "vs": physics["vs"],
        "q": physics["q"], "k": physics["k"], "stress": physics["stress"], "k_sta": physics["k_sta"],
        "x0": float(x_axis[0]), "x1": float(x_axis[-1]), "nx": int(x_axis.size),
        "y0": float(y_axis[0]), "y1": float(y_axis[-1]), "ny": int(y_axis.size),
    }, sort_keys=True)


def run_volume(payload):
    x_axis, y_axis, _weight, stations, _inside = _grid_inputs(payload)
    physics = _physics_from(payload)
    stride = _display_stride(y_axis.size, x_axis.size, limit=8000)
    x_s = x_axis[::stride]
    y_s = y_axis[::stride]
    key = _volume_key(stations, physics, x_s, y_s)
    with _volume_lock:
        cached = _volume_cache["key"] == key
        volume = None if not cached else _volume_cache["volume"]
        x_km = None if not cached else _volume_cache["x_km"]
        y_km = None if not cached else _volume_cache["y_km"]
        z_km = None if not cached else _volume_cache["z_km"]
        station_xy = None if not cached else _volume_cache["stations"]
    if volume is None:
        prefactor = _prefactor_for(stations, physics)
        volume = np.empty((len(VOLUME_DEPTHS), y_s.size, x_s.size), dtype=float)
        for index, depth in enumerate(VOLUME_DEPTHS):
            volume[index] = combined_mw(
                stations, float(depth), x_s, y_s, physics["k_sta"], prefactor
            )
        x_km = np.asarray(x_s, dtype=float) / 1000.0
        y_km = np.asarray(y_s, dtype=float) / 1000.0
        z_km = np.asarray(VOLUME_DEPTHS, dtype=float) / 1000.0
        station_xy = np.asarray(stations, dtype=float) / 1000.0
        with _volume_lock:
            _volume_cache.update({
                "key": key, "volume": volume, "x_km": x_km, "y_km": y_km,
                "z_km": z_km, "stations": station_xy,
            })
    finite = volume[np.isfinite(volume)]
    if finite.size == 0:
        raise ValueError("The design grid has no magnitudes to draw.")
    vmin = float(np.min(finite))
    vmax = float(np.max(finite))
    if abs(vmax - vmin) < 1e-6:
        vmax = vmin + 1e-3
    choices = np.asarray(ISO_CHOICES, dtype=float)
    raw_iso = payload.get("iso_mw")
    if raw_iso is None or str(raw_iso).strip() == "":
        iso_mw = float(choices[int(np.argmin(np.abs(choices - float(np.median(finite)))))])
    else:
        iso_mw = float(raw_iso)
    triangles = isosurface_triangles(volume, iso_mw, x_km, y_km, z_km)
    mesh = pack_mesh(triangles, iso_mw, vmin, vmax)
    n_fixed = int(payload.get("n_fixed") or 0)
    names = []
    for index in range(len(station_xy)):
        if index < n_fixed:
            names.append(f"F{index + 1:02d}")
        else:
            names.append(f"S{index - n_fixed + 1:02d}")
    mesh["stations"] = {
        "x": [round(float(value), 3) for value in station_xy[:, 0]],
        "y": [round(float(value), 3) for value in station_xy[:, 1]],
    }
    mesh["names"] = names
    mesh["boundary"] = [{
        "x": [float(x_km[0]), float(x_km[-1]), float(x_km[-1]), float(x_km[0]), float(x_km[0])],
        "y": [float(y_km[0]), float(y_km[0]), float(y_km[-1]), float(y_km[-1]), float(y_km[0])],
    }]
    return {
        "ok": True,
        "mesh": mesh,
        "iso_mw": float(iso_mw),
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "vmin": round(vmin, 3),
        "vmax": round(vmax, 3),
    }
