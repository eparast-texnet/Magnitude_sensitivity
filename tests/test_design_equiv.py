"""sample_stations draws from a cumulative distribution built once; the layouts must not change."""

import numpy as np
import pytest

from magnitude_sensitivity.array_design.design import sample_stations


def _original(pdf, xx, yy, n_new, min_distance, fixed, rng):
    """sample_stations as it was at commit 9af78b7, kept here as the reference."""
    flat = np.asarray(pdf, dtype=float).ravel()
    total = float(flat.sum())
    if total <= 0:
        raise ValueError("The weight map is empty. Add a weight or shrink the masked zones.")
    probability = flat / total
    chosen = [np.asarray(point, dtype=float) for point in fixed]
    attempts = 0
    limit = max(2000, n_new * 400)
    cells = np.arange(probability.size)
    while len(chosen) < len(fixed) + n_new and attempts < limit:
        attempts += 1
        index = int(rng.choice(cells, p=probability))
        iy, ix = np.unravel_index(index, pdf.shape)
        point = np.array([xx[iy, ix], yy[iy, ix]], dtype=float)
        if min_distance > 0 and any(
            float(np.hypot(point[0] - other[0], point[1] - other[1])) <= min_distance for other in chosen
        ):
            continue
        chosen.append(point)
    return np.vstack(chosen), attempts >= limit and len(chosen) < len(fixed) + n_new


@pytest.mark.parametrize("seed", range(8))
def test_same_layouts_and_same_random_stream(seed):
    rng = np.random.default_rng(seed)
    x = np.arange(0.0, 60001.0, 1000.0)
    y = np.arange(0.0, 40001.0, 1000.0)
    xx, yy = np.meshgrid(x, y)
    pdf = np.exp(-((xx - 30000) ** 2 + (yy - 20000) ** 2) / (2 * 9000.0 ** 2))
    pdf[rng.random(pdf.shape) < 0.4] = 0.0
    fixed = [np.array(p) for p in rng.uniform(0, 40000, size=(int(rng.integers(0, 4)), 2))]
    # Spacing 0 (no check), on the grid step (boundary ties) and so large that placing fails.
    for min_distance in (0.0, 1000.0, 7000.0, 45000.0):
        a = np.random.default_rng(1000 + seed)
        b = np.random.default_rng(1000 + seed)
        for _ in range(5):
            want = _original(pdf, xx, yy, 6, min_distance, fixed, a)
            got = sample_stations(pdf, xx, yy, 6, min_distance, fixed, b)
            assert got[1] == want[1]
            assert got[0].tobytes() == want[0].tobytes()
        assert a.random() == b.random()


def test_invalid_weights_are_an_input_error():
    xx, yy = np.meshgrid(np.arange(3.0), np.arange(3.0))
    pdf = np.ones((3, 3))
    pdf[1, 1] = np.nan
    with pytest.raises(ValueError):
        sample_stations(pdf, xx, yy, 2, 0.0, [], np.random.default_rng(0))
