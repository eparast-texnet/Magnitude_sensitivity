"""Homogeneous closed-form magnitude: Mo/R^3 per station and the K-station combined Mw grid.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import math

import numpy as np
from scipy.special import lambertw


def mo_prefactor(u_values, rho, vp, vs, q_factor, k_stress, delta_sigma):
    """Closed-form Mo/R^3, one value per station. Same algebra as v9."""
    u_values = np.atleast_1d(np.asarray(u_values, dtype=float))
    f_rad = 4.0 / (3.0 * math.pi)
    c_u = u_values * (8.0 * np.pi**2 * rho * vp**3) / f_rad
    b_coef = (7.0 / 16.0) / ((2.0 * np.pi * k_stress * vs) ** 3)
    d_coef = delta_sigma / (b_coef * c_u)
    alpha = np.pi / (4.0 * q_factor * vp)
    w_value = np.real(lambertw(alpha * d_coef))
    return c_u * (alpha**2) * np.exp(w_value) / (w_value**2)


def combined_mw(stations, depth_m, x_axis, y_axis, k_sta, prefactor):
    xx, yy = np.meshgrid(x_axis, y_axis)
    n_sta = len(stations)
    if n_sta == 0:
        raise ValueError("There are no stations to combine.")
    diff = stations[:, None, :] - stations[None, :, :]
    nearest = np.argsort(np.sqrt(np.sum(diff * diff, axis=2)), axis=0)
    mw_all = np.empty((n_sta, xx.shape[0], xx.shape[1]), dtype=float)
    depth2 = float(depth_m) ** 2
    for i_sta in range(n_sta):
        radius = np.sqrt(
            (xx - stations[i_sta, 0]) ** 2
            + (yy - stations[i_sta, 1]) ** 2
            + depth2
        )
        radius = np.maximum(radius, 1e-6)
        moment = prefactor[i_sta] * (radius ** 3)
        mw_all[i_sta] = (2.0 / 3.0) * np.log10(moment) - 6.03
    k_use = min(int(k_sta), n_sta)
    # Running minimum over the station groups: the same values as stacking every
    # group and taking np.min(axis=0), without a second station-by-grid array.
    combined = None
    for i_sta in range(n_sta):
        grouped = np.max(mw_all[nearest[:k_use, i_sta]], axis=0)
        combined = grouped if combined is None else np.minimum(combined, grouped)
    return combined
