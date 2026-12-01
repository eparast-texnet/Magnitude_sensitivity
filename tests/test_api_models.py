"""The request models must hand every value to the services unchanged.

Every request of the golden cases goes through its model first. The model's
output must equal the request exactly (same keys, same values, same Python
types), and the cases must still match the golden file.
"""

import copy
import json
import math

import pytest

from cases import build_cases, differences
from magnitude_sensitivity.api import models
from magnitude_sensitivity.deterministic import render
from test_baseline import GOLDEN_CASES, INTENDED_CHANGES, PackageAdapter


def _identical(a, b, path="$"):
    assert type(a) is type(b), f"{path}: {type(a).__name__} != {type(b).__name__}"
    if isinstance(a, dict):
        assert set(a) == set(b), f"{path}: keys differ"
        for key in a:
            _identical(a[key], b[key], f"{path}.{key}")
    elif isinstance(a, list):
        assert len(a) == len(b), f"{path}: length differs"
        for index, (x, y) in enumerate(zip(a, b)):
            _identical(x, y, f"{path}[{index}]")
    elif isinstance(a, float) and math.isnan(a):
        assert math.isnan(b), path
    else:
        assert a == b, f"{path}: {a!r} != {b!r}"


def _through(model, payload):
    # JSON round trip first: that is what the HTTP layer receives.
    sent = json.loads(json.dumps(payload))
    passed = models.as_payload(model.model_validate(sent))
    _identical(passed, sent)
    return passed


class ModelAdapter(PackageAdapter):
    """The package adapter, with every request passed through its model first."""

    def __init__(self, folder):
        super().__init__(folder)
        # Plain functions that PackageAdapter stores on the instance.
        for name, model in (
            ("det_preview", models.DetPreview),
            ("ad_run_design", models.AdRun),
            ("ad_run_sensitivity", models.AdSensitivity),
            ("ad_run_volume", models.AdVolume),
            ("ad_shapefile", models.AdShapefile),
        ):
            work = getattr(self, name)
            setattr(self, name, lambda payload, work=work, model=model: work(_through(model, payload)))

    def det_run(self, payload):
        return super().det_run(_through(models.DetRun, payload))

    def det_view(self, run, payload):
        _through(models.DetView, dict(payload, run_id="0" * 12))
        return super().det_view(run, payload)

    def ad_optimize(self, payload, seed):
        return super().ad_optimize(_through(models.AdOptimize, payload), seed)


@pytest.fixture(scope="module")
def results(tmp_path_factory, request):
    def no_basemap(_ax):
        raise RuntimeError("offline")

    original = render.add_basemap
    render.add_basemap = no_basemap
    request.addfinalizer(lambda: setattr(render, "add_basemap", original))
    return build_cases(ModelAdapter(tmp_path_factory.mktemp("results")))


@pytest.mark.parametrize("name", sorted(GOLDEN_CASES))
def test_golden_cases_through_the_models(results, name):
    expected = copy.deepcopy(GOLDEN_CASES[name])
    if name in INTENDED_CHANGES:
        INTENDED_CHANGES[name](expected)
    assert differences(expected, json.loads(json.dumps(results[name]))) == []
