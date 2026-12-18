"""Deterministic magnitude-sensitivity runs: read the request, compute, store, draw.

`compute_case` holds the calculation. `run_case`, `update_view` and
`figure_png` add storage and drawing around it.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import csv
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np
import pandas as pd

from ..core.isosurface import isosurface_triangles
from ..core.physics import combined_mw, mo_prefactor
from ..core.shells import build_shells
from .coords import latlon_to_utm, utm_to_latlon
from .grid import MAX_CELLS, axis_nodes, depth_nodes, limit_spacing
from .layers import (
    bound_layer, display_from_payload, events_inside, events_on_plan, frequency_range, layers_on_map,
    parameter_rows, read_display, read_events, scene_layers, update_display, write_display,
)
from .render import render_plan_bytes, render_plan_file
from .scene import _midpoint_sections, add_scene_overlay, mesh_lonlat, pack_mesh, scene_geo
from .shapefile import _mask_outside_rings, geometries_from_upload, points_in_rings, rings_from_upload
from .tables import _num, _unit_scale, noise_columns, read_table, station_frame

DEPTH_CHOICES = [0, 500, 1000, 1500, 2000, 2500, 3000, 4000, 5000, 6000, 8000, 10000]
ISO_CHOICES = [-1, -0.5, 0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4]
RESULTS_URL = "api/deterministic/results"

# pyplot keeps global state, so figures are drawn one at a time.
_RENDER_LOCK = threading.Lock()


class CaseStore:
    """Per-run folders holding case.npz, case.json, display.json, mw.png and stations.csv."""

    def __init__(self, root):
        self.root = Path(root)

    def create(self):
        run_id = uuid.uuid4().hex[:12]
        folder = self.root / run_id
        folder.mkdir(parents=True, exist_ok=True)
        return run_id, folder

    def folder(self, run_id):
        token = str(run_id or "")
        if re.fullmatch(r"[0-9a-f]{12}", token) is None:
            raise ValueError("Unknown result.")
        folder = (self.root / token).resolve()
        if self.root.resolve() not in folder.parents or not (folder / "case.npz").is_file():
            raise ValueError("This result is no longer available. Run the case again.")
        return folder

    def file(self, run_id, name):
        """A stored output file, or None when it does not exist."""
        if name not in ("mw.png", "stations.csv"):
            return None
        try:
            target = self.folder(run_id) / name
        except ValueError:
            return None
        return target if target.is_file() else None


def preview_table(payload):
    df = read_table(payload.get("csv_text", ""))
    zone = int(_num(payload, "utm_zone")) if "utm_zone" in payload else 13
    letter = str(payload.get("utm_letter") or "R")
    frame = station_frame(df, payload.get("coord_mode", "auto"), zone, letter)
    extent = {
        "east_min_m": float(np.min(frame["east"])),
        "east_max_m": float(np.max(frame["east"])),
        "north_min_m": float(np.min(frame["north"])),
        "north_max_m": float(np.max(frame["north"])),
        "lon_min": None if not np.isfinite(frame["lon"]).any() else float(np.nanmin(frame["lon"])),
        "lon_max": None if not np.isfinite(frame["lon"]).any() else float(np.nanmax(frame["lon"])),
        "lat_min": None if not np.isfinite(frame["lat"]).any() else float(np.nanmin(frame["lat"])),
        "lat_max": None if not np.isfinite(frame["lat"]).any() else float(np.nanmax(frame["lat"])),
    }
    return {
        "ok": True,
        "n_stations": int(len(frame["east"])),
        "coord_mode": frame["mode"],
        "columns": [str(c) for c in df.columns],
        "noise_columns": noise_columns(df),
        "extent": extent,
    }


def compute_case(payload):
    """Everything the run calculates, before anything is stored or drawn."""
    df = read_table(payload.get("csv_text", ""))
    zone = int(_num(payload, "utm_zone"))
    letter = str(payload.get("utm_letter") or "R").strip().upper()[:1] or "R"
    frame = station_frame(df, payload.get("coord_mode", "auto"), zone, letter)
    aoi_mode = str(payload.get("aoi_mode") or "square").lower()
    clip = bool(payload.get("clip", True))
    notes = [f"Coordinates read as {frame['mode']}."]
    rings = None

    if aoi_mode.startswith("shape"):
        rings, shp_name = rings_from_upload(payload.get("shapefile"))
        if not np.isfinite(frame["lon"]).any():
            lon, lat = utm_to_latlon(frame["east"], frame["north"], zone, letter)
            frame["lon"] = lon
            frame["lat"] = lat
        inside = points_in_rings(frame["lon"], frame["lat"], rings)
        ring_lon = np.concatenate([ring[:, 0] for ring in rings])
        ring_lat = np.concatenate([ring[:, 1] for ring in rings])
        lon_min, lon_max = float(np.min(ring_lon)), float(np.max(ring_lon))
        lat_min, lat_max = float(np.min(ring_lat)), float(np.max(ring_lat))
        corners_e, corners_n = latlon_to_utm(
            [lat_min, lat_min, lat_max, lat_max],
            [lon_min, lon_max, lon_min, lon_max],
            zone, letter,
        )
        xmin, xmax = float(np.min(corners_e)), float(np.max(corners_e))
        ymin, ymax = float(np.min(corners_n)), float(np.max(corners_n))
        geographic = True
        notes.append(f"Area from shapefile {shp_name}.")
    elif aoi_mode == "latlon":
        lon_min = _num(payload, "lon_min")
        lon_max = _num(payload, "lon_max")
        lat_min = _num(payload, "lat_min")
        lat_max = _num(payload, "lat_max")
        if lon_min >= lon_max or lat_min >= lat_max:
            raise ValueError("Lat/lon box min must be less than max.")
        if not np.isfinite(frame["lon"]).any():
            lon, lat = utm_to_latlon(frame["east"], frame["north"], zone, letter)
            frame["lon"] = lon
            frame["lat"] = lat
        inside = (
            (frame["lon"] >= lon_min) & (frame["lon"] <= lon_max)
            & (frame["lat"] >= lat_min) & (frame["lat"] <= lat_max)
        )
        corners_e, corners_n = latlon_to_utm(
            [lat_min, lat_min, lat_max, lat_max],
            [lon_min, lon_max, lon_min, lon_max],
            zone, letter,
        )
        xmin, xmax = float(np.min(corners_e)), float(np.max(corners_e))
        ymin, ymax = float(np.min(corners_n)), float(np.max(corners_n))
        geographic = True
    else:
        scale = _unit_scale(payload.get("area_units", "km"))
        xmin = _num(payload, "east_min") * scale
        xmax = _num(payload, "east_max") * scale
        ymin = _num(payload, "north_min") * scale
        ymax = _num(payload, "north_max") * scale
        if xmin >= xmax or ymin >= ymax:
            raise ValueError("Area min must be less than max.")
        inside = (
            (frame["east"] >= xmin) & (frame["east"] <= xmax)
            & (frame["north"] >= ymin) & (frame["north"] <= ymax)
        )
        geographic = False
        lon_min = lat_min = lon_max = lat_max = None

    if clip:
        if not np.any(inside):
            raise ValueError(
                "No stations fall inside the area. Check the box, the units, "
                "and whether the file is lat/lon or easting/northing."
            )
        for key in ("east", "north", "lon", "lat", "names"):
            frame[key] = frame[key][inside]
        frame["df"] = frame["df"].iloc[np.flatnonzero(inside)].reset_index(drop=True)
        notes.append(f"{len(frame['east'])} stations inside the area.")
    else:
        notes.append(f"{len(frame['east'])} stations, area filter off.")

    u_dot = _num(payload, "u_dot")
    if u_dot <= 0:
        raise ValueError("Amplitude threshold u must be positive.")
    if str(payload.get("noise_mode")) == "column":
        column = payload.get("noise_column")
        if column not in frame["df"].columns:
            raise ValueError("Choose a noise column from the station file.")
        noise = pd.to_numeric(frame["df"][column], errors="coerce").to_numpy(dtype=float)
        missing = ~np.isfinite(noise) | (noise <= 0)
        noise = noise.copy()
        noise[missing] = u_dot
        notes.append(
            f"Noise from '{column}': {int(np.sum(~missing))} values, "
            f"{int(np.sum(missing))} replaced with {u_dot:.3e}."
        )
    else:
        noise = np.full(len(frame["east"]), u_dot)
        notes.append(f"Noise set to {u_dot:.3e} m/s for every station.")

    vp = _num(payload, "Vp")
    vs = _num(payload, "Vs")
    rho = _num(payload, "rho")
    q_factor = _num(payload, "Q")
    k_stress = _num(payload, "k_stress")
    delta_sigma = _num(payload, "delta_sigma")
    depth_m = abs(_num(payload, "depth"))
    k_sta = int(_num(payload, "K"))
    spacing = _num(payload, "grid_spacing_m")
    vmin = _num(payload, "vmin")
    vmax = _num(payload, "vmax")
    view_mode = str(payload.get("view_mode") or "2d").lower()
    if view_mode not in ("2d", "3d"):
        view_mode = "2d"
    for name, value in (("Vp", vp), ("Vs", vs), ("rho", rho), ("Q", q_factor),
                        ("k", k_stress), ("stress drop", delta_sigma),
                        ("grid spacing", spacing)):
        if value <= 0:
            raise ValueError(f"{name} must be positive.")
    if k_sta < 1:
        raise ValueError("K must be at least 1.")
    if vmin >= vmax:
        raise ValueError("Color min must be less than color max.")

    cell_cap = 8000 if view_mode == "3d" else MAX_CELLS
    spacing, space_notes = limit_spacing(xmin, xmax, ymin, ymax, spacing, cell_cap)
    notes.extend(space_notes)
    x_axis = axis_nodes(xmin, xmax, spacing)
    y_axis = axis_nodes(ymin, ymax, spacing)
    stations = np.column_stack([frame["east"], frame["north"]])
    prefactor = mo_prefactor(noise, rho, vp, vs, q_factor, k_stress, delta_sigma)
    volume = None
    depths = np.array([depth_m], dtype=float)
    iso_mw = None
    if view_mode == "3d":
        dz = _num(payload, "dz")
        if dz <= 0:
            raise ValueError("Depth step must be positive.")
        depths, depth_notes = depth_nodes(_num(payload, "z_min"), _num(payload, "z_max"), dz)
        notes.extend(depth_notes)
        if not np.any(np.abs(depths - depth_m) <= 1.0):
            depths = np.sort(np.append(depths, depth_m))
        iso_mw = _num(payload, "iso_mw")
        volume = np.empty((len(depths), len(y_axis), len(x_axis)), dtype=float)
        for i_depth, z_value in enumerate(depths):
            volume[i_depth] = combined_mw(
                stations, float(z_value), x_axis, y_axis, k_sta, prefactor
            )
        depth_index = int(np.argmin(np.abs(depths - depth_m)))
        depth_m = float(depths[depth_index])
        combo = volume[depth_index]
        notes.append(
            f"3D volume: {len(depths)} depths from {depths[0]:.0f} m to {depths[-1]:.0f} m. "
            f"Isosurface at Mw {iso_mw:g}."
        )
    cross_sections = bool(payload.get("cross_sections")) and view_mode == "3d"
    if view_mode != "3d":
        combo = combined_mw(stations, depth_m, x_axis, y_axis, k_sta, prefactor)
    elif volume is None or len(depths) < 2:
        cross_sections = False
        if payload.get("cross_sections"):
            notes.append("Midpoint cross-sections need at least two depths.")
    elif cross_sections:
        notes.append("East–west and north–south sections are drawn through the middle of the area.")

    if geographic:
        xx, yy = np.meshgrid(x_axis, y_axis)
        lon_g, lat_g = utm_to_latlon(xx, yy, zone, letter)
        x_plot = lon_g.reshape(xx.shape)
        y_plot = lat_g.reshape(yy.shape)
        sta_x, sta_y = frame["lon"], frame["lat"]
        xlabel, ylabel = "Longitude", "Latitude"
        box = None if rings else np.array([
            [lon_min, lat_min], [lon_max, lat_min], [lon_max, lat_max],
            [lon_min, lat_max], [lon_min, lat_min],
        ], dtype=float)
        alpha = float(payload.get("overlay_alpha") or 0.55)
        alpha = min(max(alpha, 0.15), 0.95)
    else:
        xx, yy = np.meshgrid(x_axis / 1000.0, y_axis / 1000.0)
        x_plot, y_plot = xx, yy
        sta_x = frame["east"] / 1000.0
        sta_y = frame["north"] / 1000.0
        xlabel, ylabel = "Easting (km)", "Northing (km)"
        box = np.array([
            [xmin, ymin], [xmax, ymin], [xmax, ymax], [xmin, ymax], [xmin, ymin],
        ], dtype=float) / 1000.0
        alpha = 1.0

    if rings is not None:
        combo, volume = _mask_outside_rings(combo, volume, x_axis, y_axis, rings, zone, letter)

    return {
        "frame": frame, "noise": noise, "notes": notes, "rings": rings,
        "stations": stations, "prefactor": prefactor,
        "x_axis": x_axis, "y_axis": y_axis, "x_plot": x_plot, "y_plot": y_plot,
        "sta_x": sta_x, "sta_y": sta_y, "combo": combo, "depths": depths, "volume": volume,
        "box": box, "xlabel": xlabel, "ylabel": ylabel, "k_sta": k_sta,
        "vmin": vmin, "vmax": vmax, "alpha": alpha, "geographic": geographic,
        "view_mode": view_mode, "cross_sections": cross_sections,
        "zone": zone, "letter": letter, "depth_m": depth_m, "iso_mw": iso_mw,
    }


def _plan_title(view_mode, depth_m, k_sta):
    return (
        f"Plan view\ndepth {depth_m / 1000:.1f} km, K={k_sta}"
        if view_mode == "3d"
        else f"Magnitude sensitivity\ndepth {depth_m / 1000:.1f} km, K={k_sta}"
    )


def _beyond_axis(value, axis):
    """True when a coordinate lies more than half a cell past either end of a grid axis."""
    if len(axis) < 2:
        return False
    low = axis[0] - (axis[1] - axis[0]) / 2.0
    high = axis[-1] + (axis[-1] - axis[-2]) / 2.0
    return value < low or value > high


def _volume_range(volume):
    """Lowest and highest Mw in a 3D volume, so the page can say when an
    isosurface level has no surface. None for a 2D run."""
    if volume is None:
        return None
    finite = np.asarray(volume, dtype=float)
    finite = finite[np.isfinite(finite)]
    if finite.size == 0:
        return None
    return {"min": float(np.min(finite)), "max": float(np.max(finite))}


def _scene_extras(payload, mesh, volume, axes_km, vmin, vmax, geographic, zone, letter):
    """The 3D page's additions next to the mesh: lon/lat ("geo") when the run is
    on the map, and the nested surfaces ("shells") when the request asks for them.
    Neither changes the mesh itself."""
    geo = scene_geo(mesh, zone, letter) if geographic else None
    shells = None
    if payload.get("shells") is True:
        shells = build_shells(
            volume, ISO_CHOICES, *axes_km,
            lambda triangles, level: pack_mesh(triangles, level, vmin, vmax),
        )
        if geographic:
            for shell in shells:
                shell.update(mesh_lonlat(shell, zone, letter))
    return {"geo": geo, "shells": shells}


def _station_mw(combo, x_axis, y_axis, stations):
    """Mw at each station: its grid cell, or the nearest cell that has a value.

    A station beyond the grid (possible when the area filter is off) gets None:
    the grid has no value there, and the nearest edge cell is not its Mw.
    """
    mw_at = []
    finite_cells = np.argwhere(np.isfinite(combo))
    for i_sta in range(len(stations)):
        if _beyond_axis(stations[i_sta, 0], x_axis) or _beyond_axis(stations[i_sta, 1], y_axis):
            mw_at.append(None)
            continue
        ix = int(np.argmin(np.abs(x_axis - stations[i_sta, 0])))
        iy = int(np.argmin(np.abs(y_axis - stations[i_sta, 1])))
        if not np.isfinite(combo[iy, ix]) and finite_cells.size:
            dist2 = (finite_cells[:, 0] - iy) ** 2 + (finite_cells[:, 1] - ix) ** 2
            iy, ix = finite_cells[int(np.argmin(dist2))]
        mw_at.append(float(combo[iy, ix]))
    return mw_at


def run_case(payload, store):
    case = compute_case(payload)
    frame = case["frame"]
    noise = case["noise"]
    notes = case["notes"]
    rings = case["rings"]
    stations = case["stations"]
    x_axis = case["x_axis"]
    y_axis = case["y_axis"]
    x_plot = case["x_plot"]
    y_plot = case["y_plot"]
    sta_x = case["sta_x"]
    sta_y = case["sta_y"]
    combo = case["combo"]
    depths = case["depths"]
    volume = case["volume"]
    box = case["box"]
    k_sta = case["k_sta"]
    vmin = case["vmin"]
    vmax = case["vmax"]
    alpha = case["alpha"]
    geographic = case["geographic"]
    view_mode = case["view_mode"]
    cross_sections = case["cross_sections"]
    zone = case["zone"]
    letter = case["letter"]
    depth_m = case["depth_m"]
    iso_mw = case["iso_mw"]

    # What is drawn on the map besides the magnitudes. None of it changes a number.
    display = display_from_payload(payload)
    events, events_how = read_events(payload.get("events_csv"), payload.get("event_mag_type"))
    f_min, f_max = frequency_range(payload)
    display["events"] = events_inside(events, x_plot, y_plot, geographic, zone, letter)
    display["parameters"] = {
        "Vp": _num(payload, "Vp"), "Vs": _num(payload, "Vs"), "Q": _num(payload, "Q"),
        "delta_sigma": _num(payload, "delta_sigma"), "rho": _num(payload, "rho"),
        "f_min": f_min, "f_max": f_max, "u_mean": float(np.mean(noise)) if len(noise) else None,
    }
    if len(events):
        notes.append(
            f"{len(events)} catalog events, {len(display['events'])} inside the map. {events_how} "
            "Circles use the map's Ml colours; a larger circle is a larger magnitude."
        )
    if display["contours"]:
        notes.append("Contour lines every 0.2 Ml are drawn on the magnitude colours.")

    run_id, folder = store.create()
    scene = {
        "stations": stations,
        "prefactor": case["prefactor"],
        "x_axis": x_axis,
        "y_axis": y_axis,
        "x_plot": np.asarray(x_plot, dtype=float),
        "y_plot": np.asarray(y_plot, dtype=float),
        "sta_x": np.asarray(sta_x, dtype=float),
        "sta_y": np.asarray(sta_y, dtype=float),
        "sta_names": np.asarray([str(name) for name in frame["names"]], dtype="U64"),
        "combo": np.asarray(combo, dtype=float),
        "depths": np.asarray(depths, dtype=float),
        "volume": np.asarray(volume, dtype=float) if volume is not None else np.zeros((0,), dtype=float),
        "box": np.asarray(box, dtype=float) if box is not None else np.zeros((0, 2), dtype=float),
    }
    meta = {
        "xlabel": case["xlabel"],
        "ylabel": case["ylabel"],
        "k_sta": int(k_sta),
        "vmin": float(vmin),
        "vmax": float(vmax),
        "alpha": float(alpha),
        "geographic": bool(geographic),
        "view_mode": view_mode,
        "cross_sections": bool(cross_sections),
        "utm_zone": int(zone),
        "utm_letter": letter,
        "rings": [] if not rings else [np.asarray(ring, dtype=float).tolist() for ring in rings],
    }
    np.savez_compressed(folder / "case.npz", **scene)
    (folder / "case.json").write_text(json.dumps(meta), encoding="utf-8")
    write_display(folder, display)
    mesh = None
    extras = {"geo": None, "shells": None}
    if view_mode == "3d":
        axes_km = (x_axis / 1000.0, y_axis / 1000.0, depths / 1000.0)
        triangles = isosurface_triangles(volume, float(iso_mw), *axes_km)
        mesh = pack_mesh(triangles, iso_mw, vmin, vmax)
        add_scene_overlay(mesh, stations, rings, zone, letter, frame["names"])
        extras = _scene_extras(payload, mesh, volume, axes_km, vmin, vmax, geographic, zone, letter)
        extras["scene_layers"] = scene_layers(display, vmin, vmax, zone, letter)
    sections = (
        _midpoint_sections(volume, depths, x_plot, y_plot, depth_m) if cross_sections else None
    )
    with _RENDER_LOCK:
        render_plan_file(
            folder / "mw.png", combo, x_plot, y_plot, sta_x, sta_y, vmin, vmax,
            case["xlabel"], case["ylabel"], _plan_title(view_mode, depth_m, k_sta),
            box, rings, geographic, alpha,
            sections=sections, **_layer_args(display, frame["names"], geographic, zone, letter),
        )

    finite_combo = combo[np.isfinite(combo)]
    if finite_combo.size == 0:
        raise ValueError("The magnitude grid is empty inside the area.")
    mw_at = _station_mw(combo, x_axis, y_axis, stations)
    station_rows = []
    with (folder / "stations.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["station", "easting_m", "northing_m", "longitude", "latitude", "u_m_s", "mw"])
        for i_sta, name in enumerate(frame["names"]):
            station_rows.append({
                "name": str(name),
                "noise": float(noise[i_sta]),
                "mw": mw_at[i_sta],
            })
            writer.writerow([
                name, frame["east"][i_sta], frame["north"][i_sta],
                frame["lon"][i_sta], frame["lat"][i_sta], noise[i_sta], mw_at[i_sta],
            ])

    notes.append(
        f"Plan depth {depth_m:.0f} m. Mw min {np.min(finite_combo):.2f}, "
        f"max {np.max(finite_combo):.2f}, median {np.median(finite_combo):.2f}."
    )
    return {
        "ok": True,
        "run_id": run_id,
        "mw_url": f"{RESULTS_URL}/{run_id}/mw.png",
        "plan_url": f"{RESULTS_URL}/{run_id}/mw.png",
        "stations_url": f"{RESULTS_URL}/{run_id}/stations.csv",
        "depth_m": float(depth_m),
        "depths": [float(value) for value in (depths if view_mode == "3d" else DEPTH_CHOICES)],
        "iso_mw": None if iso_mw is None else float(iso_mw),
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "mesh": mesh,
        "geo": extras["geo"],
        "shells": extras["shells"],
        "scene_layers": extras.get("scene_layers"),
        "volume_mw": _volume_range(volume) if view_mode == "3d" else None,
        "stats": {
            "n_stations": int(len(stations)),
            "nx": int(len(x_axis)),
            "ny": int(len(y_axis)),
            "mw_min": float(np.min(finite_combo)),
            "mw_max": float(np.max(finite_combo)),
            "mw_median": float(np.median(finite_combo)),
            "view_mode": view_mode,
            "n_depth": 0 if volume is None else int(volume.shape[0]),
        },
        "stations": station_rows,
        "log": "\n".join(notes),
    }


def _case_station_names(folder, stored):
    """Names saved with the case, or the first column of the station table."""
    if "sta_names" in stored and len(stored["sta_names"]):
        return stored["sta_names"]
    table_path = folder / "stations.csv"
    if table_path.is_file():
        table = pd.read_csv(table_path)
        if len(table.columns) and len(table):
            return table.iloc[:, 0].astype(str).str.strip().to_numpy()
    return None


def _layer_args(display, names, geographic, zone, letter):
    """Keyword arguments of the plan renderer for the run's display settings."""
    return {
        "sta_names": names if display.get("station_labels", True) else None,
        "contours": bool(display.get("contours")),
        "events_xy": events_on_plan(display.get("events"), geographic, zone, letter),
        "overlays": layers_on_map(display.get("overlays"), geographic, zone, letter),
    }


def _stored_view(store, run_id, depth_m):
    """A stored case at one depth: the plan grid, its masks, title and sections."""
    folder = store.folder(run_id)
    stored = np.load(folder / "case.npz")
    stored = {key: np.array(stored[key]) for key in stored.files}
    meta = json.loads((folder / "case.json").read_text(encoding="utf-8"))
    rings = [np.asarray(ring, dtype=float) for ring in (meta.get("rings") or [])]
    box = stored["box"]
    if box.size == 0:
        box = None
    view_mode = meta["view_mode"]
    depths = np.asarray(stored["depths"], dtype=float)
    volume = np.asarray(stored["volume"], dtype=float)
    if view_mode == "3d" and volume.ndim == 3 and volume.size:
        depth_index = int(np.argmin(np.abs(depths - depth_m)))
        depth_m = float(depths[depth_index])
        combo = volume[depth_index]
    else:
        combo = combined_mw(
            stored["stations"], depth_m, stored["x_axis"], stored["y_axis"],
            int(meta["k_sta"]), stored["prefactor"],
        )
    combo, volume = _mask_outside_rings(
        combo, volume, stored["x_axis"], stored["y_axis"], rings,
        meta.get("utm_zone", 13), meta.get("utm_letter") or "R",
    )
    names = _case_station_names(folder, stored)
    sections = None
    if meta.get("cross_sections"):
        sections = _midpoint_sections(
            volume, depths, stored["x_plot"], stored["y_plot"], depth_m
        )
    return {
        "folder": folder, "stored": stored, "meta": meta, "rings": rings, "box": box,
        "display": read_display(folder),
        "view_mode": view_mode, "depths": depths, "volume": volume, "combo": combo,
        "depth_m": depth_m, "names": names, "sections": sections,
        "title": _plan_title(view_mode, depth_m, meta["k_sta"]),
    }


def _restate_station_table(table_path, mw_at):
    """Rewrite the Mw column of stations.csv for the depth on show; return the table rows."""
    with table_path.open(newline="", encoding="utf-8") as handle:
        lines = list(csv.reader(handle))
    header, body = lines[0], lines[1:]
    mw_col = header.index("mw")
    noise_col = header.index("u_m_s")
    rows = []
    for line, mw in zip(body, mw_at):
        line[mw_col] = "" if mw is None else mw
        rows.append({"name": line[0], "noise": float(line[noise_col]), "mw": None if mw is None else float(mw)})
    _write_csv_whole(table_path, [header] + body)
    return rows


def _write_csv_whole(path, lines, tries=10):
    """Write a CSV beside `path`, then swap it in.

    A download running at the same moment gets the old table or the new one,
    never half of one. On Windows the swap fails while a download still holds
    the file open; it is retried briefly and, as a last resort, the table is
    written in place as before.
    """
    partial = path.with_name(path.name + ".partial")
    with partial.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(lines)
    for attempt in range(tries):
        try:
            os.replace(partial, path)
            return
        except PermissionError:
            time.sleep(0.02 * (attempt + 1))
    with path.open("w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(lines)
    partial.unlink(missing_ok=True)


def update_view(payload, store):
    view = _stored_view(store, payload.get("run_id"), abs(_num(payload, "depth")))
    folder = view["folder"]
    stored = view["stored"]
    meta = view["meta"]
    rings = view["rings"]
    combo = view["combo"]
    depths = view["depths"]
    view_mode = view["view_mode"]
    # Station labels, map style and shapefile layers may change after the run.
    display = update_display(view["display"], payload)
    if display != view["display"]:
        write_display(folder, display)
    with _RENDER_LOCK:
        render_plan_file(
            folder / "mw.png", combo, stored["x_plot"], stored["y_plot"],
            stored["sta_x"], stored["sta_y"], meta["vmin"], meta["vmax"],
            meta["xlabel"], meta["ylabel"], view["title"], view["box"], rings or None,
            meta["geographic"], meta["alpha"], sections=view["sections"],
            **_layer_args(display, view["names"], meta["geographic"],
                          meta.get("utm_zone", 13), meta.get("utm_letter") or "R"),
        )
    mesh = None
    iso_mw = None
    extras = {"geo": None, "shells": None}
    if view_mode == "3d":
        iso_mw = _num(payload, "iso_mw")
        axes_km = (stored["x_axis"] / 1000.0, stored["y_axis"] / 1000.0, depths / 1000.0)
        triangles = isosurface_triangles(view["volume"], iso_mw, *axes_km)
        mesh = pack_mesh(triangles, iso_mw, meta["vmin"], meta["vmax"])
        zone = int(meta.get("utm_zone", 13))
        letter = str(meta.get("utm_letter") or "R")
        add_scene_overlay(mesh, stored["stations"], rings, zone, letter, view["names"])
        extras = _scene_extras(
            payload, mesh, view["volume"], axes_km, meta["vmin"], meta["vmax"],
            bool(meta.get("geographic")), zone, letter,
        )
        extras["scene_layers"] = scene_layers(display, meta["vmin"], meta["vmax"], zone, letter)
    finite = combo[np.isfinite(combo)]
    station_rows = _restate_station_table(
        folder / "stations.csv",
        _station_mw(combo, stored["x_axis"], stored["y_axis"], stored["stations"]),
    )
    return {
        "ok": True,
        "run_id": folder.name,
        "plan_url": f"{RESULTS_URL}/{folder.name}/mw.png",
        "stations": station_rows,
        "depth_m": float(view["depth_m"]),
        "depths": [float(value) for value in (depths if view_mode == "3d" else DEPTH_CHOICES)],
        "iso_mw": iso_mw,
        "iso_levels": [float(value) for value in ISO_CHOICES],
        "mesh": mesh,
        "geo": extras["geo"],
        "shells": extras["shells"],
        "scene_layers": extras.get("scene_layers"),
        "volume_mw": _volume_range(view["volume"]) if view_mode == "3d" else None,
        "stats": {
            "view_mode": view_mode,
            "mw_min": None if finite.size == 0 else float(np.min(finite)),
            "mw_max": None if finite.size == 0 else float(np.max(finite)),
            "mw_median": None if finite.size == 0 else float(np.median(finite)),
        },
    }


def figure_png(payload, store, dpi=1200):
    """Plan view at 1200 dpi with a north arrow, a kilometre scale and the run's parameters.

    Station names, contours, events and shapefile layers are drawn as on the page.
    """
    view = _stored_view(store, payload.get("run_id"), abs(float(payload.get("depth") or 0.0)))
    stored = view["stored"]
    meta = view["meta"]
    display = view["display"]
    with _RENDER_LOCK:
        png = render_plan_bytes(
            view["combo"], stored["x_plot"], stored["y_plot"], stored["sta_x"], stored["sta_y"],
            meta["vmin"], meta["vmax"], meta["xlabel"], meta["ylabel"], view["title"],
            view["box"], view["rings"] or None, meta["geographic"], meta["alpha"],
            dpi=dpi, sections=view["sections"], parameter_rows=parameter_rows(display.get("parameters")),
            **_layer_args(display, view["names"], meta["geographic"],
                          meta.get("utm_zone", 13), meta.get("utm_letter") or "R"),
        )
    return png, "magnitude_sensitivity_1200dpi.png"


def shapefile_layer(payload):
    """One shapefile, read for drawing on the map: its lines and points in longitude/latitude.

    The page keeps the layer (label, colour, on/off) and sends it with each run
    or view, so nothing is shared between users of a hosted tool.
    """
    lines, points, shp_name = geometries_from_upload(payload.get("shapefile"))
    lines, points = bound_layer(lines, points)
    return {
        "ok": True,
        "name": shp_name,
        "lines": lines,
        "points": points,
        "n_vertices": int(sum(len(line) for line in lines)),
        "n_points": len(points),
    }
