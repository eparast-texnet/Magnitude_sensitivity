"""Station CSV reading: column detection, noise columns, and the station frame.

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import io

import numpy as np
import pandas as pd

from .coords import latlon_to_utm


def _match_col(columns, *candidates):
    cols = {str(c).lower().strip(): c for c in columns}
    for name in candidates:
        if name in cols:
            return cols[name]
    for key, original in cols.items():
        for name in candidates:
            if not key.startswith(name):
                continue
            rest = key[len(name):]
            if rest == "" or rest[0] in " (":
                return original
    return None


def _is_coord_or_name(column):
    key = str(column).lower().strip()
    reserved = (
        "latitude", "lat", "longitude", "lon", "long",
        "easting", "east", "northing", "north", "x", "y",
        "station", "station code", "stations", "name", "code",
        "network", "network code", "zone", "zone number", "zone letter",
    )
    return any(
        key == name or (key.startswith(name) and (key[len(name):] == "" or key[len(name)] in " ("))
        for name in reserved
    )


def _num(payload, key):
    try:
        value = float(payload[key])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"{key} must be a number") from exc
    if not np.isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return value


def _unit_scale(units):
    name = str(units).strip().lower()
    if name.startswith("mi"):
        return 1609.344
    if name.startswith("km"):
        return 1000.0
    return 1.0


def read_table(csv_text):
    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("The station file is empty.")
    df = pd.read_csv(io.StringIO(text))
    if len(df) == 0:
        raise ValueError("The station file has no rows.")
    return df


def noise_columns(df):
    found = []
    for column in df.columns:
        if _is_coord_or_name(column):
            continue
        values = pd.to_numeric(df[column], errors="coerce")
        if int(values.notna().sum()) >= max(1, int(0.3 * len(df))):
            found.append(str(column))
    return found


def _is_coordinate_column(column):
    key = str(column).lower().strip()
    reserved = (
        "latitude", "lat", "longitude", "lon", "long",
        "easting", "east", "northing", "north", "x", "y",
    )
    return any(
        key == name or (key.startswith(name) and (len(key) == len(name) or key[len(name)] in " ("))
        for name in reserved
    )


def _station_name_column(df):
    """Station label column. These files keep the name in the first column."""
    columns = list(df.columns)
    if not columns:
        return None
    named = _match_col(columns, "station code", "station", "stations", "sta", "site", "name")
    if named is not None and "network" in str(named).lower():
        named = _match_col(columns, "station code", "station", "stations", "sta", "site")
    first = columns[0]
    if not _is_coordinate_column(first) and "network" not in str(first).lower():
        return first
    return named


def station_frame(df, coord_mode, zone, letter):
    lat_col = _match_col(df.columns, "latitude", "lat")
    lon_col = _match_col(df.columns, "longitude", "lon", "long")
    east_col = _match_col(df.columns, "easting", "east", "x")
    north_col = _match_col(df.columns, "northing", "north", "y")
    name_col = _station_name_column(df)
    mode = str(coord_mode or "auto").lower()
    if mode == "auto":
        if lat_col and lon_col:
            mode = "latlon"
        elif east_col and north_col:
            mode = "utm"
        else:
            raise ValueError(
                "Need latitude/longitude or easting/northing columns. "
                f"Found: {list(df.columns)}"
            )
    if mode == "latlon":
        if not (lat_col and lon_col):
            raise ValueError("Lat/lon mode needs latitude and longitude columns.")
        lat = df[lat_col].to_numpy(dtype=float)
        lon = df[lon_col].to_numpy(dtype=float)
        east, north = latlon_to_utm(lat, lon, zone, letter)
    elif mode == "utm":
        if not (east_col and north_col):
            raise ValueError("Easting/northing mode needs those two columns.")
        east = df[east_col].to_numpy(dtype=float)
        north = df[north_col].to_numpy(dtype=float)
        lon = np.full(len(east), np.nan)
        lat = np.full(len(north), np.nan)
    else:
        raise ValueError("Coordinate mode must be auto, latlon, or utm.")
    if name_col:
        names = df[name_col].astype(str).str.strip().to_numpy()
    else:
        names = np.array([f"S{i+1:03d}" for i in range(len(df))], dtype=object)
    good = np.isfinite(east) & np.isfinite(north)
    return {
        "east": east[good],
        "north": north[good],
        "lon": np.asarray(lon, dtype=float)[good],
        "lat": np.asarray(lat, dtype=float)[good],
        "names": names[good],
        "index": np.flatnonzero(good),
        "mode": mode,
        "df": df.iloc[np.flatnonzero(good)].reset_index(drop=True),
    }
