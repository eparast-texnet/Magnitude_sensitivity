"""The HTTP layer returns what the calculation functions return."""

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cases import DET_DEFAULTS, SENS_DEFAULTS, differences
from magnitude_sensitivity.api.app import create_app
from magnitude_sensitivity.deterministic import service

GOLDEN = json.loads(
    (Path(__file__).resolve().parent / "baseline" / "golden" / "baseline.json").read_text(encoding="utf-8")
)

XY_DESIGN = {
    "mode": "xy", "xmin": 0, "xmax": 100000, "ymin": 0, "ymax": 100000, "spacing": 2000,
    "weights": [
        {"x": 30000, "y": 60000, "sigma": 15000, "amplitude": 3},
        {"x": 70000, "y": 35000, "sigma": 10000, "amplitude": 1},
    ],
    "fixed": [], "brushes": [], "aoi": [],
    "n_new": 5, "min_distance": 4000, "n_iter": 12, "min_azimuth": 180, "seed": "7",
}


@pytest.fixture()
def client(tmp_path):
    return TestClient(create_app(tmp_path))


def test_health(client):
    assert client.get("/api/health").json() == {"ok": True}


def test_deterministic_run_view_and_files(client):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    golden = GOLDEN["deterministic/square_2d"]
    assert run["stats"] == golden["run"]["result"]["stats"]
    assert run["stations"] == golden["run"]["result"]["stations"]
    assert run["log"] == golden["run"]["result"]["log"]

    png = client.get(run["plan_url"])
    assert png.status_code == 200 and png.content[:8] == b"\x89PNG\r\n\x1a\n"
    table = client.get(run["stations_url"])
    assert table.text.replace("\r\n", "\n") == golden["run"]["stations_csv"].replace("\r\n", "\n")

    view = client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 3000}).json()
    assert view["stats"] == golden["view_3000"]["stats"]


def test_deterministic_view_restates_station_table(client):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    original_csv = client.get(run["stations_url"]).text

    deeper = client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 8000}).json()
    assert [r["name"] for r in deeper["stations"]] == [r["name"] for r in run["stations"]]
    assert [r["noise"] for r in deeper["stations"]] == [r["noise"] for r in run["stations"]]
    assert all(d["mw"] > r["mw"] for d, r in zip(deeper["stations"], run["stations"]))
    assert client.get(run["stations_url"]).text != original_csv

    back = client.post(
        "/api/deterministic/view", json={"run_id": run["run_id"], "depth": run["depth_m"]}
    ).json()
    assert back["stations"] == run["stations"]
    assert client.get(run["stations_url"]).text == original_csv


def test_deterministic_3d_reports_the_volume_range(client):
    """An isosurface level outside the volume gives no surface; the range tells the page why."""
    payload = dict(DET_DEFAULTS, view_mode="3d", grid_spacing_m=4000, iso_mw=4)
    run = client.post("/api/deterministic/run", json=payload).json()
    low, high = run["volume_mw"]["min"], run["volume_mw"]["max"]
    assert low < high < 4
    assert run["mesh"]["empty"]

    level = round((low + high) / 2, 1)
    view = client.post("/api/deterministic/view",
                       json={"run_id": run["run_id"], "depth": 2000, "iso_mw": level}).json()
    assert view["volume_mw"] == run["volume_mw"]
    assert not view["mesh"]["empty"]

    flat = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    assert flat["volume_mw"] is None


def test_deterministic_figure_download(client, monkeypatch):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    original = service.figure_png
    monkeypatch.setattr(service, "figure_png", lambda payload, store: original(payload, store, dpi=60))
    figure = client.post("/api/deterministic/figure", json={"run_id": run["run_id"], "depth": 2000})
    assert figure.status_code == 200
    assert figure.headers["content-type"] == "image/png"
    assert "magnitude_sensitivity_1200dpi.png" in figure.headers["content-disposition"]


def test_input_errors_are_readable(client):
    answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, Vp=-1))
    assert answer.status_code == 400
    assert answer.json() == {"ok": False, "error": "Vp must be positive."}
    for dz in (0, -500):
        answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, view_mode="3d", dz=dz))
        assert answer.status_code == 400
        assert answer.json() == {"ok": False, "error": "Depth step must be positive."}


def test_result_paths_cannot_leave_the_store(client):
    assert client.get("/api/deterministic/results/abcdefabcdef/mw.png").status_code == 404
    assert client.get("/api/deterministic/results/..%2F..%2Fx/case.npz").status_code == 404
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    assert client.get(f"/api/deterministic/results/{run['run_id']}/case.npz").status_code == 404


def test_array_design_flow(client):
    design = client.post("/api/array-design/run", json=XY_DESIGN).json()
    assert differences(GOLDEN["array_design/design/xy"], design) == []

    follow = dict(SENS_DEFAULTS, x=design["x"], y=design["y"], weight=design["weight"])
    sens = client.post("/api/array-design/sensitivity", json=dict(follow, designs=design["designs"])).json()
    assert differences(GOLDEN["array_design/sensitivity/xy"], sens) == []

    best = design["designs"][design["best"]]
    started = client.post("/api/array-design/optimize", json=dict(
        follow, stations=best["stations"], n_fixed=0, move=[1], iterations=5, min_distance=4000, radius="",
    )).json()
    assert started["ok"] and started["total"] == 5
    job = {"state": "running"}
    for _ in range(2000):
        job = client.get("/api/array-design/job", params={"id": started["job"]}).json()
        if job["state"] != "running":
            break
    assert job["state"] == "done" and len(job["stations"]) == len(best["stations"])
    assert client.get("/api/array-design/job", params={"id": "nope"}).json()["state"] == "error"


def test_hosted_mode_needs_the_secret(tmp_path):
    hosted = TestClient(create_app(tmp_path, secret="s3cret"))
    assert hosted.get("/api/health").status_code == 403
    assert hosted.get("/api/health", headers={"X-MagSens-Secret": "wrong"}).status_code == 403
    assert hosted.get("/api/health", headers={"X-MagSens-Secret": "s3cret"}).json() == {"ok": True}


def test_unknown_api_address(client):
    assert client.get("/api/nothing").status_code == 404


def test_malformed_request_names_the_field(client):
    answer = client.post("/api/array-design/run", json=dict(XY_DESIGN, fixed=[[1000]]))
    assert answer.status_code == 400
    body = answer.json()
    assert body["ok"] is False and "fixed.0" in body["error"]

    answer = client.post("/api/deterministic/run", json=dict(DET_DEFAULTS, Vp={"value": 3000}))
    assert answer.status_code == 400 and "Vp" in answer.json()["error"]

    answer = client.post("/api/deterministic/run", json=[1, 2, 3])
    assert answer.status_code == 400 and answer.json()["ok"] is False

    answer = client.post("/api/deterministic/run", content=b"{not json", headers={"Content-Type": "application/json"})
    assert answer.status_code == 400 and answer.json()["ok"] is False


def test_missing_view_depth_is_an_input_error(client):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    answer = client.post("/api/deterministic/view", json={"run_id": run["run_id"]})
    assert answer.status_code == 400
    assert answer.json() == {"ok": False, "error": "depth must be a number"}


def test_server_faults_are_500_without_details(client, monkeypatch, capsys):
    def broken(_payload):
        raise KeyError("internal detail")

    monkeypatch.setattr(service, "preview_table", broken)
    answer = client.post("/api/deterministic/preview", json={"csv_text": "a,b\n1,2\n"})
    assert answer.status_code == 500
    assert answer.json()["ok"] is False
    assert "internal detail" not in answer.json()["error"]
    assert "internal detail" in capsys.readouterr().err


def test_api_reference_only_when_standalone(tmp_path):
    standalone = TestClient(create_app(tmp_path))
    assert standalone.get("/docs").status_code == 200
    schema = standalone.get("/openapi.json").json()
    assert "/api/deterministic/run" in schema["paths"]
    hosted = TestClient(create_app(tmp_path, secret="s3cret"))
    headers = {"X-MagSens-Secret": "s3cret"}
    assert hosted.get("/docs", headers=headers).status_code == 404
    assert hosted.get("/openapi.json", headers=headers).status_code == 404


def test_concurrent_searches_are_capped(client, monkeypatch):
    import threading

    from magnitude_sensitivity.array_design import optimizer

    release = threading.Event()
    original = optimizer._optimize_worker

    def slow_worker(job_id, prep):
        release.wait(10)
        original(job_id, prep)

    monkeypatch.setattr(optimizer, "_optimize_worker", slow_worker)
    design = client.post("/api/array-design/run", json=XY_DESIGN).json()
    best = design["designs"][design["best"]]
    request = dict(SENS_DEFAULTS, x=design["x"], y=design["y"], weight=design["weight"],
                   stations=best["stations"], n_fixed=0, move=[1], iterations=3, min_distance=4000)
    started = [client.post("/api/array-design/optimize", json=request) for _ in range(optimizer.MAX_RUNNING)]
    assert all(answer.status_code == 200 for answer in started)
    refused = client.post("/api/array-design/optimize", json=request)
    assert refused.status_code == 400 and "already running" in refused.json()["error"]
    release.set()
    for answer in started:
        job = {"state": "running"}
        for _ in range(2000):
            job = client.get("/api/array-design/job", params={"id": answer.json()["job"]}).json()
            if job["state"] != "running":
                break
        assert job["state"] == "done"
    assert client.post("/api/array-design/optimize", json=request).status_code == 200
    release.set()


def test_array_design_rejects_non_finite_numbers(client):
    answer = client.post("/api/array-design/run", json=dict(XY_DESIGN, spacing="inf"))
    assert answer.status_code == 400
    assert answer.json() == {"ok": False, "error": "spacing must be a finite number."}


def test_station_table_rewrite_leaves_no_partial_file(client, tmp_path):
    run = client.post("/api/deterministic/run", json=DET_DEFAULTS).json()
    client.post("/api/deterministic/view", json={"run_id": run["run_id"], "depth": 8000})
    folder = tmp_path / "results" / run["run_id"]
    assert sorted(p.name for p in folder.iterdir()) == [
        "case.json", "case.npz", "display.json", "mw.png", "stations.csv",
    ]


def test_focus_needs_its_center(client):
    design = client.post("/api/array-design/run", json=XY_DESIGN).json()
    request = dict(SENS_DEFAULTS, x=design["x"], y=design["y"], weight=design["weight"],
                   designs=design["designs"], focus={"rx": 1000, "ry": 1000})
    answer = client.post("/api/array-design/sensitivity", json=request)
    assert answer.status_code == 400 and "center x and y" in answer.json()["error"]
