"""UTM <-> longitude/latitude for the deterministic tool (pyproj, falling back to utm).

Use or modification of this software must cite this repository.
See LICENSE and CITATION.cff.
"""

import numpy as np

try:
    import utm
except ImportError:
    utm = None


def _utm_epsg(zone, letter):
    number = int(zone)
    if not 1 <= number <= 60:
        raise ValueError("UTM zone must be from 1 to 60.")
    return (32600 if str(letter).upper() >= "N" else 32700) + number


def latlon_to_utm(lat, lon, zone, letter):
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs(
            "EPSG:4326", f"EPSG:{_utm_epsg(zone, letter)}", always_xy=True
        )
        east, north = transformer.transform(lon, lat)
        return np.asarray(east, dtype=float), np.asarray(north, dtype=float)
    except Exception:
        if utm is None:
            raise ValueError("Lat/lon conversion needs pyproj or the utm package.")
        east = np.empty(lon.shape, dtype=float)
        north = np.empty(lat.shape, dtype=float)
        for i, (la, lo) in enumerate(zip(np.ravel(lat), np.ravel(lon))):
            try:
                e, n, _, _ = utm.from_latlon(
                    float(la), float(lo),
                    force_zone_number=int(zone),
                    force_zone_letter=str(letter),
                )
            except TypeError:
                e, n, _, _ = utm.from_latlon(
                    float(la), float(lo), force_zone_number=int(zone)
                )
            east.ravel()[i] = e
            north.ravel()[i] = n
        return east, north


def utm_to_latlon(east, north, zone, letter):
    east = np.asarray(east, dtype=float).ravel()
    north = np.asarray(north, dtype=float).ravel()
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs(
            f"EPSG:{_utm_epsg(zone, letter)}", "EPSG:4326", always_xy=True
        )
        lon, lat = transformer.transform(east, north)
        return np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)
    except Exception:
        if utm is None:
            raise ValueError("Lat/lon conversion needs pyproj or the utm package.")
        lon = np.empty(east.shape, dtype=float)
        lat = np.empty(north.shape, dtype=float)
        northern = str(letter).upper() >= "N"
        for i, (e, n) in enumerate(zip(east, north)):
            la, lo = utm.to_latlon(float(e), float(n), int(zone), northern=northern)
            lat[i] = la
            lon[i] = lo
        return lon, lat
