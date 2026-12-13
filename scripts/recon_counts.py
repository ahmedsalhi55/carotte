"""Phase 0 recon: reproduce every AOI count quoted in docs/RECON.md.

Run after `carotte refdata`:  uv run python scripts/recon_counts.py
"""

import duckdb

from carotte.aoi import ENVELOPE_SQL

SONDAGES = "data/refdata/sondages/sigeom.gpkg"
EXAMINE = "data/refdata/examine/sigeom.gpkg"

con = duckdb.connect()
con.execute("LOAD spatial")


def q(sql: str) -> list[tuple[object, ...]]:
    return con.execute(sql).fetchall()


con.execute(f"""create table h as select * exclude(geom), ST_X(geom) lon, ST_Y(geom) lat
  from ST_Read('{SONDAGES}', layer='F5E02_FORAGE_DIAMANT') where ST_Intersects(geom, {ENVELOPE_SQL})""")
con.execute(f"""create table d as select * exclude(geom)
  from ST_Read('{EXAMINE}', layer='E6E02_DOCUMENT') where ST_Intersects(geom, {ENVELOPE_SQL})""")
con.execute(
    f"create table li as select * exclude(geom) from ST_Read('{SONDAGES}', layer='F5E05_UNITE_LITHOLOGIQUE')"
)
con.execute(
    f"create table mi as select * exclude(geom) from ST_Read('{SONDAGES}', layer='F5E06_SEQUENCE_MINERALISATION')"
)

print(
    "SIGÉOM holes in AOI, distinct reports:", q("select count(*), count(distinct NUMR_RAPR) from h")
)
print("UTM zones (FUS):", q("select FUS, count(*) from h group by 1"))
print(
    "era: holes, reports:",
    q("""select case when AN_FORG < 1960 then 'pre1960' when AN_FORG < 1990 then '1960-89'
    when AN_FORG < 9990 then '1990+' else 'unknown(9999)' end e, count(*), count(distinct NUMR_RAPR) from h group by 1 order by 1"""),
)
print(
    "sentinels dip=-99, az=999, year>=9990, null length:",
    q(
        "select count(*) filter (PLON_DEPR=-99), count(*) filter (AZMT_DEPR=999), count(*) filter (AN_FORG>=9990), count(*) filter (LONG_TOTAL is null) from h"
    ),
)
print("location precision code:", q("select CODE_PREC_LOCL, count(*) from h group by 1 order by 1"))
print(
    "holes per report p25/p50/p75/p90:",
    q(
        "select quantile_cont(n,[0.25,0.5,0.75,0.9]) from (select count(*) n from h group by NUMR_RAPR)"
    ),
)
print(
    "lithology rows / holes covered:",
    q("select count(*), count(distinct li.NUMR_FORG_DIAMN) from li join h using (NUMR_FORG_DIAMN)"),
)
print(
    "mineralised sequences / holes covered:",
    q("select count(*), count(distinct mi.NUMR_FORG_DIAMN) from mi join h using (NUMR_FORG_DIAMN)"),
)
print(
    "mineralised sequences by element/unit:",
    q(
        "select CODE_ELMN_CHIM, CODE_UNITE_TENR, count(*) from mi join h using (NUMR_FORG_DIAMN) group by 1,2 order by 3 desc limit 5"
    ),
)
print("EXAMINE docs touching AOI:", q("select count(*) from d"))
print(
    "  by type:",
    q(
        "select regexp_extract(NUMR_RAPR,'^[A-Z]+'), count(*) from d group by 1 order by 2 desc limit 5"
    ),
)
print(
    "  GM docs declaring drill holes, sum of holes:",
    q(
        "select count(*), sum(NOMB_TROU_SOND) from d where NUMR_RAPR like 'GM%' and NOMB_TROU_SOND > 0"
    ),
)
print(
    "  language flags (FR, EN, bilingual) of those:",
    q("""select CODE_INDC_LANG_FRAN, CODE_INDC_LANG_ANGL, CODE_INDC_LANG_BILN, count(*)
    from d where NUMR_RAPR like 'GM%' and NOMB_TROU_SOND > 0 group by all order by 4 desc"""),
)
print(
    "  URL_NUMR_RAPR filled:", q("select count(*) filter (coalesce(URL_NUMR_RAPR,'') <> '') from d")
)
print(
    "language by era (reports with SIGÉOM holes):",
    q("""select case when min(h.AN_FORG)<1960 then 'pre1960' when min(h.AN_FORG)<1990 then '1960-89' else '1990+' end era,
    any_value(d.CODE_INDC_LANG_FRAN) fr, any_value(d.CODE_INDC_LANG_ANGL) en, count(distinct h.NUMR_RAPR)
    from h join d using (NUMR_RAPR) where h.NUMR_RAPR like 'GM%' group by h.NUMR_RAPR""")
    and q("""
    with r as (select h.NUMR_RAPR, min(h.AN_FORG) y, any_value(d.CODE_INDC_LANG_FRAN) fr from h join d using (NUMR_RAPR)
               where h.NUMR_RAPR like 'GM%' group by 1)
    select case when y<1960 then 'pre1960' when y<1990 then '1960-89' else '1990+' end, fr, count(*) from r group by all order by 1, 2"""),
)
