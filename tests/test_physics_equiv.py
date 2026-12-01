"""combined_mw keeps a running minimum instead of a station-by-grid array; the values must not change."""

import numpy as np
import pytest

from magnitude_sensitivity.core.physics import combined_mw, mo_prefactor


def _original(stations, depth_m, x_axis, y_axis, k_sta, prefactor):
    """combined_mw as it was at commit 9af78b7, kept here as the reference."""
    xx, yy = np.meshgrid(x_axis, y_axis)
    n_sta = len(stations)
    diff = stations[:, None, :] - stations[None, :, :]
    nearest = np.argsort(np.sqrt(np.sum(diff * diff, axis=2)), axis=0)
    mw_all = np.empty((n_sta, xx.shape[0], xx.shape[1]), dtype=float)
    depth2 = float(depth_m) ** 2
    for i_sta in range(n_sta):
        radius = np.sqrt((xx - stations[i_sta, 0]) ** 2 + (yy - stations[i_sta, 1]) ** 2 + depth2)
        radius = np.maximum(radius, 1e-6)
        moment = prefactor[i_sta] * (radius ** 3)
        mw_all[i_sta] = (2.0 / 3.0) * np.log10(moment) - 6.03
    k_use = min(int(k_sta), n_sta)
    grouped = np.empty_like(mw_all)
    for i_sta in range(n_sta):
        grouped[i_sta] = np.max(mw_all[nearest[:k_use, i_sta]], axis=0)
    return np.min(grouped, axis=0)


@pytest.mark.parametrize("seed", range(6))
def test_matches_original(seed):
    rng = np.random.default_rng(seed)
    n_sta = int(rng.integers(1, 40))
    stations = rng.uniform(0, 80000, size=(n_sta, 2))
    stations[0] = stations[-1]  # a duplicate station: ties in the neighbour sort
    prefactor = mo_prefactor(rng.uniform(5e-9, 5e-8, n_sta), 2500, 3000, 1800, 140, 0.32, 1e6)
    if seed % 2:
        prefactor[rng.integers(n_sta)] = np.nan
        prefactor[rng.integers(n_sta)] = np.inf
        prefactor[rng.integers(n_sta)] = 0.0
    x_axis = np.linspace(-10000, 90000, 57)
    y_axis = np.linspace(0, 80000, 41)
    for depth in (0.0, 2500.0):
        for k_sta in (1, 3, n_sta + 2):
            with np.errstate(divide="ignore", invalid="ignore"):
                expected = _original(stations, depth, x_axis, y_axis, k_sta, prefactor)
                actual = combined_mw(stations, depth, x_axis, y_axis, k_sta, prefactor)
            assert actual.tobytes() == expected.tobytes()


def test_no_stations_is_an_input_error():
    with pytest.raises(ValueError):
        combined_mw(np.zeros((0, 2)), 0.0, np.arange(3.0), np.arange(3.0), 1, np.zeros(0))
