"""Geology base-map tiles from the SIGÉOM WMS, fetched once and cached on disk.

Verified 2026-12-14: the WMS answers GetMap normally but refuses browser requests that
carry an Origin header (HTTP 403), so a web page cannot use it directly. The API serves
tiles from this cache instead; a missing tile is fetched through PoliteClient (1 request
every 2 s). `carotte tiles` pre-fills the cache for the AOI.

Licence (from the WMS capabilities): "Licence du gouvernement ouvert - Québec", CC-BY 4.0.
"""

from __future__ import annotations

import math
from pathlib import Path

from carotte import aoi
from carotte.http import PoliteClient

WMS_BASE = "https://servicesvectoriels.atlas.gouv.qc.ca/IDS_SGM_WMS/service.svc/get"
LAYERS = "SGM:Geologie_regionale,SGM:Failles_regionales"
MIN_ZOOM, MAX_ZOOM = 8, 13
_R = 6378137.0
_HALF = math.pi * _R


def tile_bbox_3857(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """Web-Mercator bounds of an XYZ tile: (minx, miny, maxx, maxy) in metres."""
    size = 2 * _HALF / (2**z)
    minx = -_HALF + x * size
    maxy = _HALF - y * size
    return minx, maxy - size, minx + size, maxy


def lonlat_to_tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2**z
    x = int((lon + 180.0) / 360.0 * n)
    lat_r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_r)) / math.pi) / 2.0 * n)
    return x, y


def aoi_tiles(zooms: range = range(MIN_ZOOM, MAX_ZOOM + 1)) -> list[tuple[int, int, int]]:
    out = []
    for z in zooms:
        x0, y0 = lonlat_to_tile(aoi.LON_MIN, aoi.LAT_MAX, z)
        x1, y1 = lonlat_to_tile(aoi.LON_MAX, aoi.LAT_MIN, z)
        out += [(z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    return out


def getmap_url(z: int, x: int, y: int) -> str:
    b = tile_bbox_3857(z, x, y)
    return (
        f"{WMS_BASE}?SERVICE=WMS&VERSION=1.1.1&REQUEST=GetMap&LAYERS={LAYERS}&STYLES="
        f"&SRS=EPSG:3857&BBOX={b[0]:.3f},{b[1]:.3f},{b[2]:.3f},{b[3]:.3f}"
        "&WIDTH=256&HEIGHT=256&FORMAT=image/png&TRANSPARENT=true"
    )


def tile_path(cache: Path, z: int, x: int, y: int) -> Path:
    return cache / "wms_geology" / str(z) / str(x) / f"{y}.png"


def get_tile(client: PoliteClient, cache: Path, z: int, x: int, y: int) -> Path:
    """Path to the cached tile, fetching it once if needed."""
    if not MIN_ZOOM <= z <= MAX_ZOOM:
        raise ValueError(f"zoom {z} outside {MIN_ZOOM}..{MAX_ZOOM}")
    dest = tile_path(cache, z, x, y)
    if not dest.exists():
        client.download(getmap_url(z, x, y), dest)
    return dest
