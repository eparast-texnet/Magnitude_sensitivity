"""Nested isosurfaces ("shells") for the 3D views.

Each tool packs and colours its own meshes (the two tools keep their own
`pack_mesh`); this module only picks the levels and runs the surface for each.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

from .isosurface import isosurface_triangles


# Each level costs one isosurface (about 0.2 s on the largest 3D grid), so a
# volume spanning many preset levels is thinned to this many, evenly spaced.
MAX_SHELLS = 6


def shell_levels(volume, choices, limit=MAX_SHELLS):
    """The preset Mw levels strictly inside the volume's finite range, low to high,
    thinned evenly to at most `limit` (keeping the lowest and the highest)."""
    finite = np.asarray(volume, dtype=float)
    finite = finite[np.isfinite(finite)]
    if finite.size == 0:
        return []
    low = float(np.min(finite))
    high = float(np.max(finite))
    inside = [float(level) for level in sorted(choices) if low < float(level) < high]
    if len(inside) <= limit:
        return inside
    picks = np.unique(np.round(np.linspace(0, len(inside) - 1, limit)).astype(int))
    return [inside[index] for index in picks]


def build_shells(volume, choices, x_km, y_km, z_km, pack):
    """One packed mesh per level in `shell_levels`; levels without faces are left out.

    `pack(triangles, level)` is the calling tool's own packer, so each shell
    has exactly the colour and rounding of that tool's single surface.
    """
    shells = []
    for level in shell_levels(volume, choices):
        mesh = pack(isosurface_triangles(volume, level, x_km, y_km, z_km), level)
        if not mesh["empty"]:
            shells.append(mesh)
    return shells
