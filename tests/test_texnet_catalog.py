"""Import from the TexNet catalog: query, trimming, errors and the route. No network:
the download is replaced by a stand-in.
"""

import urllib.error
import urllib.parse

import pytest
from fastapi.testclient import TestClient

from magnitude_sensitivity.api.app import create_app
from magnitude_sensitivity.deterministic import layers, texnet

# The head of a real DownloadCsv answer (columns as sent, two events), with its byte-order mark.
ANSWER = (
    "\ufeffEventID,Evaluation Status,Evaluation Mode,Origin Date,Origin Time,Local Magnitude,Moment Magnitude,"
    "Latitude (WGS84),Latitude Error (km),Longitude (WGS84),Longitude Error (km),"
    "Depth of Hypocenter (Km.  Rel to MSL),Depth of Hypocenter (Km. Rel to Ground Surface),RMS\n"
    "texnet2025aaak,final,manual,2025-01-01,00:10:03,1.9,,31.65,0.6,-104.2,0.5,4.1,5.0,0.2\n"
    "texnet2025aaal,final,manual,2025-01-01,03:44:12,2.6,2.4,31.70,0.4,-104.1,0.4,3.0,3.9,0.1\n"
).encode("utf-8")


def _query(url):
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))


def test_query_sends_magnitude_and_whole_utc_days():
    seen = []
    texnet.import_catalog({"min_magnitude": "1.5", "start_date": "2025-01-01", "end_date": "2025-12-31"},
                          fetch=lambda url: seen.append(url) or ANSWER)
    assert seen[0].startswith(texnet.CATALOG_URL + "?")
    assert _query(seen[0]) == {"minMagnitude": "1.5", "start": "2025-01-01T00:00:00Z", "end": "2025-12-31T23:59:59Z"}


def test_dates_are_optional():
    seen = []
    texnet.import_catalog({"min_magnitude": 2, "start_date": "", "end_date": None},
                          fetch=lambda url: seen.append(url) or ANSWER)
    assert _query(seen[0]) == {"minMagnitude": "2"}


def test_url_can_point_elsewhere(monkeypatch):
    monkeypatch.setenv(texnet.URL_ENV, "http://mirror.example/csv")
    seen = []
    texnet.import_catalog({"min_magnitude": 3}, fetch=lambda url: seen.append(url) or ANSWER)
    assert seen[0].startswith("http://mirror.example/csv?")


def test_keeps_the_map_columns_and_reads_as_ml_with_depth():
    answer = texnet.import_catalog({"min_magnitude": 1.5}, fetch=lambda _url: ANSWER)
    assert answer["ok"] and answer["n_events"] == 2
    lines = answer["csv"].splitlines()
    assert lines[0].split(",") == list(texnet.KEPT_COLUMNS)
    assert "2 events, magnitude 1.5 and above" in answer["note"]
    events, note = layers.read_events(answer["csv"], "auto")
    assert events.shape == (2, 4)
    assert events[:, 2].tolist() == [1.9, 2.6]  # Local Magnitude, not converted
    assert events[:, 3].tolist() == [5.0, 3.9]  # depth below the ground surface, not below sea level
    assert "Local Magnitude" in note


@pytest.mark.parametrize("payload, message", [
    ({"min_magnitude": "big"}, "Minimum magnitude must be a number"),
    ({"min_magnitude": -1}, "zero or greater"),
    ({"min_magnitude": 1, "start_date": "01/02/2025"}, "Start date must be a date"),
    ({"min_magnitude": 1, "start_date": "2025-02-01", "end_date": "2025-01-01"}, "on or after"),
])
def test_bad_input(payload, message):
    with pytest.raises(ValueError, match=message):
        texnet.import_catalog(payload, fetch=lambda _url: ANSWER)


def test_no_events_and_not_a_table():
    header_only = ANSWER.split(b"\n")[0] + b"\n"
    with pytest.raises(ValueError, match="No earthquakes matched"):
        texnet.import_catalog({"min_magnitude": 6}, fetch=lambda _url: header_only)
    with pytest.raises(ValueError, match="not an event table"):
        texnet.import_catalog({"min_magnitude": 1}, fetch=lambda _url: b"<html>maintenance</html>")


def test_too_many_events(monkeypatch):
    monkeypatch.setattr(texnet, "MAX_EVENTS", 1)
    with pytest.raises(ValueError, match="too many events"):
        texnet.import_catalog({"min_magnitude": 1}, fetch=lambda _url: ANSWER)


def test_route(tmp_path, monkeypatch):
    monkeypatch.setattr(texnet, "_download", lambda _url: ANSWER)
    client = TestClient(create_app(tmp_path))
    ok = client.post("/api/deterministic/catalog", json={"min_magnitude": 1.5, "start_date": "2025-01-01"})
    assert ok.status_code == 200 and ok.json()["n_events"] == 2
    bad = client.post("/api/deterministic/catalog", json={"min_magnitude": -2})
    assert bad.status_code == 400 and "zero or greater" in bad.json()["error"]
    missing = client.post("/api/deterministic/catalog", json={})
    assert missing.status_code == 400 and "min_magnitude" in missing.json()["error"]


def test_unreachable_catalog_is_a_readable_error(monkeypatch):
    def refuse(*_args, **_kwargs):
        raise urllib.error.URLError(ConnectionRefusedError())

    monkeypatch.setattr(texnet.urllib.request, "urlopen", refuse)
    with pytest.raises(ValueError, match="Could not reach the TexNet catalog"):
        texnet.import_catalog({"min_magnitude": 1})
