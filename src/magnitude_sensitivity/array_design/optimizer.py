"""Local random search that moves one or two proposed stations to improve a layout.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import math
import threading
import traceback
import uuid

import numpy as np

from .geometry import _stations_ll
from .grid import _display_stride, _num
from .masks import _scored_cells, focus_mask
from .scoring import (
    _better_layout, _grid_inputs, _physics_from, _prefactor_for, _ratio_stats, _rows_from_mw,
)


MAX_JOBS = 200
# Searches that may run at the same time. Each one keeps a CPU busy.
MAX_RUNNING = 2

_jobs = {}
_job_lock = threading.Lock()
_running = threading.BoundedSemaphore(MAX_RUNNING)


def _set_job(job_id, **fields):
    with _job_lock:
        job = _jobs.get(job_id)
        if job is not None:
            job.update(fields)


def job_snapshot(job_id):
    with _job_lock:
        job = _jobs.get(str(job_id))
        if job is None:
            return {"ok": False, "state": "error", "error": "That optimization is no longer available. Start it again."}
        return dict(job)


def _sample_near(origin, radius, rng):
    """Uniform point inside a disk around the station's design location."""
    angle = float(rng.uniform(0.0, 2.0 * math.pi))
    distance = float(radius) * math.sqrt(float(rng.uniform(0.0, 1.0)))
    return np.array([
        float(origin[0]) + distance * math.cos(angle),
        float(origin[1]) + distance * math.sin(angle),
    ], dtype=float)


def _inside_axes(point, x_axis, y_axis):
    return (
        float(x_axis[0]) - 1e-6 <= float(point[0]) <= float(x_axis[-1]) + 1e-6
        and float(y_axis[0]) - 1e-6 <= float(point[1]) <= float(y_axis[-1]) + 1e-6
    )


def _on_open_ground(point, x_axis, y_axis, weight):
    """Inside the design grid and on a cell the outline and brush masks left open."""
    if not _inside_axes(point, x_axis, y_axis):
        return False
    if weight is None or np.size(weight) == 0:
        return True
    ix = int(np.argmin(np.abs(np.asarray(x_axis, dtype=float) - float(point[0]))))
    iy = int(np.argmin(np.abs(np.asarray(y_axis, dtype=float) - float(point[1]))))
    return float(weight[iy, ix]) > 0.0


def _optimize_worker(job_id, prep):
    try:
        stations0 = prep["stations"]
        move = prep["move"]
        physics = prep["physics"]
        min_distance = prep["min_distance"]
        x_axis = prep["x"]
        y_axis = prep["y"]
        inside = prep["inside"]
        weight = prep["weight"]
        stride = _display_stride(y_axis.size, x_axis.size, limit=2000)
        x_s = x_axis[::stride]
        y_s = y_axis[::stride]
        xx_s, yy_s = np.meshgrid(x_s, y_s)
        inside_s = focus_mask(xx_s, yy_s, prep.get("focus")) & prep["area"][::stride, ::stride]
        if not np.any(inside_s):
            inside_s = inside[::stride, ::stride]
        prefactor = _prefactor_for(stations0, physics)
        _, best_stats = _ratio_stats(
            stations0, physics["depth"], x_s, y_s, inside_s, physics["k_sta"], prefactor
        )
        best = stations0.copy()
        accepted = 0
        origins = {index: np.array(stations0[index], dtype=float) for index in move}
        radius = float(prep["radius"])
        rng = np.random.default_rng(prep.get("seed"))
        total = prep["iterations"]
        for step in range(1, total + 1):
            picked = {}
            placed = True
            for index in move:
                found = None
                for _attempt in range(40):
                    point = _sample_near(origins[index], radius, rng)
                    if not _on_open_ground(point, x_axis, y_axis, weight):
                        continue
                    too_close = False
                    if min_distance > 0:
                        for other_index, other in enumerate(stations0):
                            if other_index in move:
                                continue
                            if float(np.hypot(point[0] - other[0], point[1] - other[1])) <= min_distance:
                                too_close = True
                                break
                        if not too_close:
                            for previous in picked.values():
                                if float(np.hypot(point[0] - previous[0], point[1] - previous[1])) <= min_distance:
                                    too_close = True
                                    break
                    if too_close:
                        continue
                    found = point
                    break
                if found is None:
                    placed = False
                    break
                picked[index] = found
            if not placed:
                _set_job(job_id, step=step, accepted=accepted)
                continue
            trial = best.copy()
            for index, point in picked.items():
                trial[index] = point
            _, stats = _ratio_stats(
                trial, physics["depth"], x_s, y_s, inside_s, physics["k_sta"], prefactor
            )
            if _better_layout(stats, best_stats):
                best = trial
                best_stats = stats
                accepted += 1
            ratio_now = None if best_stats is None else best_stats["ratio"]
            _set_job(job_id, step=step, accepted=accepted, ratio=None if ratio_now is None else round(float(ratio_now), 3))
        mw, full_stats = _ratio_stats(
            best, physics["depth"], x_axis, y_axis, inside, physics["k_sta"], prefactor
        )
        if full_stats is None:
            raise ValueError("The new layout has no magnitudes inside the area of interest.")
        display_stride = _display_stride(mw.shape[0], mw.shape[1])
        shown = np.ones(mw.shape, dtype=bool)
        rows, finite = _rows_from_mw(
            mw[::display_stride, ::display_stride], shown[::display_stride, ::display_stride]
        )
        vmin = min(finite) if finite else 0.0
        vmax = max(finite) if finite else 1.0
        if abs(vmax - vmin) < 1e-6:
            vmax = vmin + 1e-3
        stations_out = [[float(point[0]), float(point[1])] for point in best]
        _set_job(
            job_id,
            state="done",
            ok=True,
            step=total,
            accepted=accepted,
            improved=accepted > 0,
            radius=float(prep["radius"]),
            stations=stations_out,
            stations_ll=_stations_ll(prep["payload"], best),
            median=round(full_stats["median"], 3),
            maximum=round(full_stats["maximum"], 3),
            ratio=None if full_stats["ratio"] is None else round(full_stats["ratio"], 3),
            grid=rows,
            vmin=float(vmin),
            vmax=float(vmax),
            view_x=[float(v) for v in x_axis[::display_stride]],
            view_y=[float(v) for v in y_axis[::display_stride]],
        )
    except Exception as exc:
        traceback.print_exc()
        _set_job(job_id, state="error", ok=False, error=str(exc))
    finally:
        _running.release()


def start_optimize(payload, seed=None, background=True):
    """Start the search and return its job id.

    `seed` makes the search repeatable; left out, every run differs.
    """
    x_axis, y_axis, weight, stations, area = _grid_inputs(payload)
    xx, yy = np.meshgrid(x_axis, y_axis)
    inside = _scored_cells(xx, yy, payload, weight.shape)
    physics = _physics_from(payload)
    n_fixed = int(payload.get("n_fixed") or 0)
    move = [int(index) for index in (payload.get("move") or [])]
    if len(move) < 1 or len(move) > 2:
        raise ValueError("Choose 1 or 2 proposed stations.")
    if len(set(move)) != len(move):
        raise ValueError("Choose each station once.")
    if any(index < n_fixed or index >= len(stations) for index in move):
        raise ValueError("Only proposed stations can be moved. Fixed stations stay where they are.")
    iterations = int(_num(payload, "iterations"))
    if iterations < 1:
        raise ValueError("Use at least one iteration.")
    if iterations > 300:
        iterations = 300
    min_distance = _num(payload, "min_distance")
    if min_distance < 0:
        raise ValueError("Minimum spacing cannot be negative.")
    raw_radius = payload.get("radius")
    if raw_radius is None or str(raw_radius).strip() == "":
        step = float(np.median(np.diff(x_axis))) if x_axis.size > 1 else 1000.0
        radius = min_distance if min_distance > 0 else max(step, 1000.0)
    else:
        radius = float(raw_radius)
    if radius <= 0:
        raise ValueError("Search radius must be positive.")
    prepared = {
        "stations": stations.copy(),
        "move": move,
        "physics": physics,
        "min_distance": min_distance,
        "radius": float(radius),
        "x": x_axis,
        "y": y_axis,
        "weight": np.asarray(weight, dtype=float),
        "inside": inside,
        "area": area,
        "focus": payload.get("focus"),
        "iterations": iterations,
        "seed": seed,
        "payload": {
            "mode": payload.get("mode"),
            "south": payload.get("south"),
            "west": payload.get("west"),
            "north": payload.get("north"),
        },
    }
    if not _running.acquire(blocking=False):
        raise ValueError(
            f"{MAX_RUNNING} station searches are already running. Try again when one finishes."
        )
    job_id = uuid.uuid4().hex
    with _job_lock:
        # Finished jobs are kept for polling; the oldest go first once the store is full.
        for stale in [key for key, job in _jobs.items() if job.get("state") != "running"]:
            if len(_jobs) < MAX_JOBS:
                break
            del _jobs[stale]
        _jobs[job_id] = {
            "ok": True, "state": "running", "step": 0, "total": iterations, "accepted": 0, "ratio": None,
        }
    if background:
        try:
            threading.Thread(target=_optimize_worker, args=(job_id, prepared), daemon=True).start()
        except BaseException:
            _running.release()
            raise
    else:
        _optimize_worker(job_id, prepared)
    return {"ok": True, "job": job_id, "total": iterations}
