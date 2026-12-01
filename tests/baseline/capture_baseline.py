"""Record the numerical output of the original scripts as the golden baseline.

The two original programs are read from git (commit d22fcdd, before the
package refactor), so this script keeps working after they are deleted:

    magsens_venv\\Scripts\\python tests\\baseline\\capture_baseline.py

It writes tests/baseline/golden/baseline.json. Only re-run it to add cases;
existing values must not change.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
LEGACY_COMMIT = "d22fcdd"
GOLDEN = HERE / "golden" / "baseline.json"

sys.path.insert(0, str(HERE))
from cases import build_cases  # noqa: E402


def _load_legacy(folder, filename, module_name):
    source = subprocess.run(
        ["git", "show", f"{LEGACY_COMMIT}:{filename}"],
        cwd=REPO, check=True, capture_output=True,
    ).stdout
    path = Path(folder) / (module_name + ".py")
    path.write_bytes(source)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _InlineThread:
    """Runs the optimizer worker in the calling thread."""

    def __init__(self, target, args=(), daemon=None):
        self._target = target
        self._args = args

    def start(self):
        self._target(*self._args)


class LegacyAdapter:
    def __init__(self, folder):
        self.det = _load_legacy(folder, "magnitude sensitivity.py", "legacy_deterministic")
        self.ad = _load_legacy(folder, "array_design_web.py", "legacy_array_design")
        self.det.RESULTS = Path(folder) / "results"
        self.det.RESULTS.mkdir()

        def no_basemap(_ax):
            raise RuntimeError("offline")

        self.det.add_basemap = no_basemap
        self.det_mo_prefactor = self.det.mo_prefactor
        self.det_combined_mw = self.det.combined_mw
        self.det_isosurface = self.det.isosurface_triangles
        self.ad_mo_prefactor = self.ad.mo_prefactor
        self.ad_combined_mw = self.ad.combined_mw
        self.ad_isosurface = self.ad.isosurface_triangles
        self.ad_run_design = self.ad.run_design
        self.ad_run_sensitivity = self.ad.run_sensitivity
        self.ad_run_volume = self.ad.run_volume
        self.ad_shapefile = self.ad.read_uploaded_shapefile
        self.det_preview = self.det.preview_table
        self._run_id = None

    def det_run(self, payload):
        result = self.det.run_case(payload)
        self._run_id = result["run_id"]
        folder = self.det.RESULTS / self._run_id
        stored = np.load(folder / "case.npz")
        entry = {
            "result": {k: v for k, v in result.items() if k not in ("run_id", "mw_url", "plan_url", "stations_url")},
            "stored": {key: np.array(stored[key]) for key in stored.files},
            "meta": json.loads((folder / "case.json").read_text(encoding="utf-8")),
            "stations_csv": (folder / "stations.csv").read_text(encoding="utf-8"),
        }
        return entry

    def det_view(self, _run, payload):
        result = self.det.update_view(dict(payload, run_id=self._run_id))
        return {k: v for k, v in result.items() if k not in ("run_id", "plan_url")}

    def ad_optimize(self, payload, seed):
        original_rng = np.random.default_rng
        original_thread = self.ad.threading.Thread
        np.random.default_rng = lambda *args: original_rng(seed)
        self.ad.threading.Thread = _InlineThread
        try:
            started = self.ad.start_optimize(payload)
        finally:
            np.random.default_rng = original_rng
            self.ad.threading.Thread = original_thread
        return self.ad.job_snapshot(started["job"])


def main():
    with tempfile.TemporaryDirectory() as folder:
        cases = build_cases(LegacyAdapter(folder))
    GOLDEN.parent.mkdir(parents=True, exist_ok=True)
    GOLDEN.write_text(json.dumps(cases, sort_keys=True), encoding="utf-8")
    print(f"{len(cases)} cases written to {GOLDEN} ({GOLDEN.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
