"""Phase 0 recon: fetch URLs politely (cached) and print text around a pattern.

usage: python scripts/recon_probe.py PATTERN URL [URL...]
"""

import re
import sys

from carotte.config import get_settings
from carotte.http import PoliteClient

s = get_settings()
pattern = re.compile(sys.argv[1], re.I)
with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:
    for url in sys.argv[2:]:
        html = c.get_text(url)
        txt = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
        links = re.findall(r'href="([^"]+)"', txt)
        body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", txt))
        print("==", url, len(body), "chars")
        for m in pattern.finditer(body):
            print("   ...", body[max(0, m.start() - 300) : m.end() + 300])
        print("   links:", [x for x in links if pattern.search(x)][:20])
