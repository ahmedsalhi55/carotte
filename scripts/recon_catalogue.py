"""Phase 0 recon: query the Données Québec CKAN catalogue for SIGÉOM datasets."""

import sys

from carotte.config import get_settings
from carotte.http import PoliteClient

s = get_settings()
API = "https://www.donneesquebec.ca/recherche/api/3/action/"
with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:
    for q in sys.argv[1:]:
        r = c.get_json(API + "package_search?rows=10&q=" + q)
        for p in r["result"]["results"]:
            print(
                "##",
                p["name"],
                "|",
                p["title"],
                "| licence:",
                p.get("license_id"),
                p.get("license_title"),
                "| org:",
                p.get("organization", {}).get("name"),
            )
            for res in p.get("resources", []):
                print(
                    "   -",
                    res.get("format"),
                    "|",
                    res.get("name"),
                    "|",
                    res.get("url"),
                    "|",
                    res.get("size"),
                )
