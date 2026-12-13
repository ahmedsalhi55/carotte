"""Area of interest: Val-d'Or – Bourlamaque district (see docs/DECISIONS.md, ADR-003).

Defined once here; `carotte refdata` writes it to data/aoi.geojson.
Coordinates are NAD83 geographic (EPSG:4269), the CRS of the SIGÉOM layers.
"""

from __future__ import annotations

import json
from pathlib import Path

LON_MIN, LON_MAX = -77.95, -77.55
LAT_MIN, LAT_MAX = 48.00, 48.20
CRS = "EPSG:4269"
METRIC_CRS = "EPSG:26918"  # NAD83 / UTM zone 18N; all SIGÉOM holes in the AOI report FUS=18

ENVELOPE_SQL = f"ST_MakeEnvelope({LON_MIN}, {LAT_MIN}, {LON_MAX}, {LAT_MAX})"


def geojson() -> dict[str, object]:
    ring = [
        [LON_MIN, LAT_MIN],
        [LON_MAX, LAT_MIN],
        [LON_MAX, LAT_MAX],
        [LON_MIN, LAT_MAX],
        [LON_MIN, LAT_MIN],
    ]
    return {
        "type": "FeatureCollection",
        "name": "carotte_aoi",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4269"}},
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "name": "Val-d'Or – Bourlamaque",
                    "note": "about 15 km around the Lamaque complex; see docs/DECISIONS.md ADR-003",
                },
                "geometry": {"type": "Polygon", "coordinates": [ring]},
            }
        ],
    }


def write(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(geojson(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path
