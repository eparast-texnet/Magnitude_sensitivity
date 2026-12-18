"""Events from the TexNet earthquake catalog, fetched for the Events section.

The page's "Import events from TexNet Catalog" button sends a minimum magnitude
and an optional date range; this module asks the catalog's DownloadCsv API (the
same one the TexNet Web Tools portal imports from), keeps the columns the map
uses and returns the CSV, which the page then treats like an uploaded catalog.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import csv
import io
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

CATALOG_URL = "https://catalog.texnet.beg.utexas.edu/api/Earthquake/DownloadCsv"
# A test or mirror server can stand in for the public catalog.
URL_ENV = "MAGSENS_TEXNET_CATALOG_URL"
# As in the portal's import: the catalog's identity, magnitude, location and depth columns.
KEPT_COLUMNS = (
    "EventID",
    "Evaluation Status",
    "Origin Date",
    "Origin Time",
    "Local Magnitude",
    "Moment Magnitude",
    "Latitude (WGS84)",
    "Longitude (WGS84)",
    "Depth of Hypocenter (Km. Rel to Ground Surface)",
)
MAX_BYTES = 50 * 1024 * 1024
TIMEOUT_SECONDS = 120
MAX_EVENTS = 100_000
EARLIEST = date(2017, 1, 1)  # TexNet's catalog starts in 2017.
TOO_MANY = "Your search matched too many events to import at once. Try a higher minimum magnitude or a narrower date range."


def _number(value, label):
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(label + " must be a number.") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise ValueError(label + " must be a number.")
    return number


def _date(value, label):
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(label + " must be a date (YYYY-MM-DD).") from None


def catalog_query(payload):
    """(minMagnitude, start, end) as the catalog wants them; ValueError for bad input."""
    min_mag = _number(payload.get("min_magnitude"), "Minimum magnitude")
    if min_mag < 0:
        raise ValueError("Minimum magnitude must be zero or greater.")
    start = _date(payload.get("start_date"), "Start date")
    end = _date(payload.get("end_date"), "End date")
    if start and end and end < start:
        raise ValueError("The end date must be on or after the start date.")
    query = {"minMagnitude": repr(min_mag) if min_mag != int(min_mag) else str(int(min_mag))}
    # Whole days in UTC, the end day included (as in the portal).
    if start:
        query["start"] = start.isoformat() + "T00:00:00Z"
    if end:
        query["end"] = end.isoformat() + "T23:59:59Z"
    return min_mag, start, end, query


def catalog_url(query):
    base = os.environ.get(URL_ENV) or CATALOG_URL
    return base + "?" + urllib.parse.urlencode(query)


def _download(url):
    """The catalog's answer as bytes. Network problems come back as ValueError in words."""
    request = urllib.request.Request(url, headers={"User-Agent": "magnitude-sensitivity", "Accept": "text/csv"})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            length = response.headers.get("Content-Length")
            if length and length.isdigit() and int(length) > MAX_BYTES:
                raise ValueError(TOO_MANY)
            data = response.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise ValueError(f"The TexNet catalog did not return any data (HTTP {exc.code}). Please try again later.") from None
    except (TimeoutError, socket.timeout):
        raise ValueError("The TexNet catalog took too long to respond. Try a narrower date range or a higher minimum magnitude.") from None
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise ValueError("The TexNet catalog took too long to respond. Try a narrower date range or a higher minimum magnitude.") from None
        raise ValueError("Could not reach the TexNet catalog. Check the internet connection and try again.") from None
    if len(data) > MAX_BYTES:
        raise ValueError(TOO_MANY)
    return data


def trim_catalog(data):
    """(CSV text with KEPT_COLUMNS, number of events) from the catalog's CSV bytes."""
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    fields = [name.strip() for name in (reader.fieldnames or [])]
    if not any(name in fields for name in ("Latitude (WGS84)", "Longitude (WGS84)")):
        raise ValueError("The TexNet catalog sent something that is not an event table. Please try again later.")
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(KEPT_COLUMNS)
    count = 0
    for row in reader:
        row = {(key or "").strip(): value for key, value in row.items()}
        writer.writerow([(row.get(name) or "").strip() for name in KEPT_COLUMNS])
        count += 1
        if count > MAX_EVENTS:
            raise ValueError(TOO_MANY)
    return out.getvalue(), count


def import_catalog(payload, fetch=None):
    """Answer of POST api/deterministic/catalog: {ok, csv, n_events, note}."""
    min_mag, start, end, query = catalog_query(payload)
    csv_text, count = trim_catalog((fetch or _download)(catalog_url(query)))
    if count == 0:
        raise ValueError("No earthquakes matched your search. Try a lower minimum magnitude or a wider date range.")
    period = f"{start or EARLIEST} to {end or 'today'}"
    note = f"TexNet catalog: {count} events, magnitude {min_mag:g} and above, {period} (UTC)."
    return {"ok": True, "csv": csv_text, "n_events": count, "note": note}
