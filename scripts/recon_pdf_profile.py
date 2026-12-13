"""Phase 0 recon: per-document PDF profile (text layer, scan resolution, keyword hits)."""

import re
import statistics as st

import duckdb
import pymupdf

KW = re.compile(
    r"\b(sondage|trou|forage|carotte|from|to|de|à|au|oz|g/t|dwt|azimut|azimuth|plong[ée]e|pendage|dip|collar|profondeur|depth|assay|log)\b",
    re.I,
)
con = duckdb.connect("data/carotte.duckdb", read_only=True)
rows = con.execute(
    "select doc_id, local_path, pages from documents where status='ok' order by doc_id"
).fetchall()
print(f"{'doc':<11} pg  txt_pg  chars/txtpg  img_pg  dpi_med  kw/txtpg  producer")
for doc_id, path, pages in rows:
    pdf = pymupdf.open(path)
    txt_pages, chars, img_pages, dpis, kws = 0, [], 0, [], []
    for page in pdf:
        t = page.get_text("text")
        n = len(t.strip())
        if n > 50:
            txt_pages += 1
            chars.append(n)
            kws.append(len(KW.findall(t)))
        imgs = page.get_images(full=True)
        if imgs:
            img_pages += 1
            xref = imgs[0][0]
            info = pdf.extract_image(xref) if False else None
            w = imgs[0][2]
            dpis.append(w / (page.rect.width / 72))
    prod = (pdf.metadata or {}).get("producer", "")[:30]
    print(
        f"{doc_id:<11} {pages:>3} {txt_pages:>6} {int(st.median(chars)) if chars else 0:>11} {img_pages:>7} {int(st.median(dpis)) if dpis else 0:>8} {round(st.mean(kws), 1) if kws else 0:>9}  {prod}"
    )
