"""The package must reproduce the original scripts' numbers exactly.

Golden values come from tests/baseline/capture_baseline.py, which runs the
same cases through the scripts at commit d22fcdd.
"""

import copy
import json
from pathlib import Path

import numpy as np
import pytest

from cases import build_cases, differences
from magnitude_sensitivity.array_design import design, optimizer, sensitivity, shapefile, volume
from magnitude_sensitivity.core import isosurface, physics
from magnitude_sensitivity.deterministic import render, service

GOLDEN = Path(__file__).resolve().parent / "baseline" / "golden" / "baseline.json"

# Added after the original scripts, next to the mesh: lon/lat for the 3D map view
# ("geo"), the nested isosurfaces ("shells") and the catalog events and shapefile
# layers of the 3D view ("scene_layers"). The mesh itself is compared as before.
SCENE_EXTRAS = ("geo", "shells", "scene_layers")


def _without(result, keys):
    return {k: v for k, v in result.items() if k not in keys}


class PackageAdapter:
    def __init__(self, folder):
        self.store = service.CaseStore(folder)
        self.det_mo_prefactor = self.ad_mo_prefactor = physics.mo_prefactor
        self.det_combined_mw = self.ad_combined_mw = physics.combined_mw
        self.det_isosurface = self.ad_isosurface = isosurface.isosurface_triangles
        self.det_preview = service.preview_table
        self.ad_run_design = design.run_design
        self.ad_run_sensitivity = sensitivity.run_sensitivity
        self.ad_run_volume = lambda payload: _without(volume.run_volume(payload), SCENE_EXTRAS)
        self.ad_shapefile = shapefile.read_uploaded_shapefile
        self._run_id = None

    def det_run(self, payload):
        result = service.run_case(payload, self.store)
        self._run_id = result["run_id"]
        folder = self.store.folder(self._run_id)
        stored = np.load(folder / "case.npz")
        # "volume_mw" (the 3D volume's Mw range) was added after the original scripts.
        return {
            "result": _without(result, ("run_id", "mw_url", "plan_url", "stations_url", "volume_mw")
                               + SCENE_EXTRAS),
            "stored": {key: np.array(stored[key]) for key in stored.files},
            "meta": json.loads((folder / "case.json").read_text(encoding="utf-8")),
            "stations_csv": (folder / "stations.csv").read_text(encoding="utf-8"),
        }

    def det_view(self, _run, payload):
        result = service.update_view(dict(payload, run_id=self._run_id), self.store)
        # "stations" (per-station Mw at the viewed depth) and "volume_mw" were added
        # after the original scripts.
        return _without(result, ("run_id", "plan_url", "stations", "volume_mw") + SCENE_EXTRAS)

    def ad_optimize(self, payload, seed):
        started = optimizer.start_optimize(payload, seed=seed, background=False)
        return optimizer.job_snapshot(started["job"])


@pytest.fixture(scope="module")
def results(tmp_path_factory, request):
    def no_basemap(_ax):
        raise RuntimeError("offline")

    original = render.add_basemap
    render.add_basemap = no_basemap
    request.addfinalizer(lambda: setattr(render, "add_basemap", original))
    return build_cases(PackageAdapter(tmp_path_factory.mktemp("results")))


GOLDEN_CASES = json.loads(GOLDEN.read_text(encoding="utf-8"))


def _station_beyond_grid(case):
    """PB07 lies beyond the grid (area filter off). The original scripts gave it
    the nearest edge cell's Mw; the package leaves its Mw blank."""
    run = case["run"]
    for row in run["result"]["stations"]:
        if row["name"] == "PB07":
            row["mw"] = None
    run["stations_csv"] = "\n".join(
        line.rsplit(",", 1)[0] + "," if line.startswith("PB07,") else line
        for line in run["stations_csv"].split("\n")
    )


# Deliberate changes since the original scripts, agreed with the maintainer.
# Each edits a copy of the golden case before comparing, so everything else
# in that case must still match exactly. The golden file itself is not edited.
INTENDED_CHANGES = {
    "deterministic/latlon_2d_bad_noise_column": _station_beyond_grid,
}


def test_same_case_list(results):
    assert sorted(results) == sorted(GOLDEN_CASES)


@pytest.mark.parametrize("name", sorted(GOLDEN_CASES))
def test_matches_original(results, name):
    expected = copy.deepcopy(GOLDEN_CASES[name])
    if name in INTENDED_CHANGES:
        INTENDED_CHANGES[name](expected)
    actual = json.loads(json.dumps(results[name]))
    assert differences(expected, actual) == []
