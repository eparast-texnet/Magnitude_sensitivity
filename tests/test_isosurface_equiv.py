"""The array-based isosurface must give exactly the triangles of the cell-by-cell original."""

import numpy as np
import pytest

from magnitude_sensitivity.core import physics
from magnitude_sensitivity.core.isosurface import isosurface_triangles


def _original(volume, level, x_km, y_km, z_km):
    """The cell-by-cell extractor as it was at commit 9af78b7, kept here as the reference."""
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


def _assert_same(volume, level, x_km, y_km, z_km):
    expected = _original(volume, level, x_km, y_km, z_km)
    actual = isosurface_triangles(volume, level, x_km, y_km, z_km)
    assert len(actual) == len(expected)
    for got, want in zip(actual, expected):
        assert len(got) == 3
        for p_got, p_want in zip(got, want):
            assert np.asarray(p_got).dtype == np.float64
            # Bitwise: same bytes, so -0.0 and 0.0 are told apart.
            assert np.asarray(p_got).tobytes() == np.asarray(p_want).tobytes()
    return len(expected)


def _magnitude_volume(seed, n_sta, shape, depths, nan_cells=0):
    rng = np.random.default_rng(seed)
    nz, ny, nx = shape
    stations = rng.uniform(0, 60000, size=(n_sta, 2))
    prefactor = physics.mo_prefactor(rng.uniform(5e-9, 5e-8, n_sta), 2500, 3000, 1800, 140, 0.32, 1e6)
    x = np.linspace(-5000, 65000, nx)
    y = np.linspace(0, 60000, ny)
    volume = np.stack([physics.combined_mw(stations, d, x, y, 3, prefactor) for d in depths])
    for _ in range(nan_cells):
        volume[rng.integers(nz), rng.integers(ny), rng.integers(nx)] = np.nan
    return volume, x / 1000.0, y / 1000.0, np.asarray(depths, dtype=float) / 1000.0


@pytest.mark.parametrize("seed", range(4))
def test_magnitude_volumes(seed):
    depths = np.arange(0.0, 10001.0, 1000.0)
    volume, x_km, y_km, z_km = _magnitude_volume(seed, 6 + 3 * seed, (len(depths), 23, 31), depths, nan_cells=5)
    finite = volume[np.isfinite(volume)]
    total = 0
    for level in (np.min(finite) - 1, np.percentile(finite, 10), np.median(finite), 1.0, 1.5, np.max(finite) + 1):
        total += _assert_same(volume, float(level), x_km, y_km, z_km)
    assert total > 0


def test_exact_level_ties_flat_regions_and_negative_zero():
    rng = np.random.default_rng(99)
    volume = np.round(rng.uniform(-1, 1, size=(5, 7, 9)) * 2) / 2  # values on a 0.5 lattice: many ties
    volume[2, 3:5, 2:6] = 0.0  # flat patch at the level
    volume[0, 0, 0] = np.inf
    volume[4, 6, 8] = np.nan
    x_km = np.linspace(-0.4, 0.4, 9)  # crosses zero
    y_km = np.linspace(-3, 3, 7)
    z_km = np.array([0.0, 0.5, 1.0, 1.5, 2.0])
    counts = [_assert_same(volume, level, x_km, y_km, z_km) for level in (-0.5, 0.0, 0.25, 0.5, 1)]
    assert sum(counts) > 0


def test_realistic_grid_mixes_every_cell_size():
    # The size of a 3D run: cells with 3 to 6 points are fanned in separate stacks.
    depths = np.arange(0.0, 10001.0, 1000.0)
    volume, x_km, y_km, z_km = _magnitude_volume(7, 30, (len(depths), 60, 70), depths, nan_cells=40)
    for level in (0.5, 1.0, float(np.nanmedian(volume))):
        assert _assert_same(volume, level, x_km, y_km, z_km) > 1000


def test_negative_zero_points_keep_the_original_choice():
    # Points at x = -0.0 arise when a corner equals the level and the edge falls:
    # t = 0 / (negative) = -0.0. Those cells are fanned one by one, as before.
    rng = np.random.default_rng(5)
    volume = np.round(rng.uniform(-1, 1, size=(4, 6, 6)) * 2) / 2
    x_km = np.array([-0.0, 0.0, 1.0, 2.0, 3.0, 4.0])
    y_km = np.array([-0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
    z_km = np.array([-0.0, 1.0, 2.0, 3.0])
    triangles = isosurface_triangles(volume, 0.0, x_km, y_km, z_km)
    assert any(np.any(np.signbit(np.asarray(p)) & (np.asarray(p) == 0.0)) for tri in triangles for p in tri)
    for level in (-0.5, 0.0, 0.5):
        _assert_same(volume, level, x_km, y_km, z_km)


def test_small_and_degenerate_shapes():
    for shape in ((1, 4, 4), (4, 1, 4), (2, 2, 2)):
        volume = np.arange(np.prod(shape), dtype=float).reshape(shape)
        _assert_same(volume, 1.5, np.arange(shape[2], dtype=float),
                     np.arange(shape[1], dtype=float), np.arange(shape[0], dtype=float))
    all_nan = np.full((3, 3, 3), np.nan)
    assert isosurface_triangles(all_nan, 1.0, np.arange(3.0), np.arange(3.0), np.arange(3.0)) == []
