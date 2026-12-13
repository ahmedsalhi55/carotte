"""Command-line entry point: `carotte <stage> [--limit N] [--doc GMxxxxx]`.

Stages are added as they are built. Phase 0 ships `refdata` and `acquire`.
"""

from __future__ import annotations

import csv
from pathlib import Path

import typer

from carotte.config import get_settings
from carotte.http import PoliteClient
from carotte.log import configure_logging
from carotte.store import connect

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    configure_logging("DEBUG" if verbose else "INFO")


@app.command()
def refdata() -> None:
    """Download SIGÉOM reference datasets (drill holes, EXAMINE footprints)."""
    from carotte import aoi
    from carotte.sources.sigeom import DATASETS, fetch_dataset

    s = get_settings()
    aoi.write(s.data_dir / "aoi.geojson")
    with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:
        for ds in DATASETS.values():
            fetch_dataset(c, ds, s.data_dir)


@app.command()
def acquire(
    doc: list[str] = typer.Option([], "--doc", help="GM number, e.g. 'GM 04429'. Repeatable."),
    doc_list: Path | None = typer.Option(None, "--list", help="CSV with a doc_id column."),
    limit: int | None = typer.Option(None, "--limit"),
) -> None:
    """Download main report PDFs from EXAMINE and record them in the manifest."""
    from carotte.stages.acquire import acquire_one

    ids = list(doc)
    if doc_list:
        with doc_list.open(newline="", encoding="utf-8") as f:
            ids += [row["doc_id"] for row in csv.DictReader(f)]
    if limit is not None:
        ids = ids[:limit]
    if not ids:
        raise typer.BadParameter("give --doc or --list")
    s = get_settings()
    with (
        PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c,
        connect(s.data_dir) as con,
    ):
        results = [acquire_one(c, con, d, s.data_dir) for d in ids]
    for r in results:
        typer.echo(f"{r.doc_id:<12} {r.status:<8} {r.error}")


if __name__ == "__main__":
    app()
