"""Command-line entry point: `carotte <stage> [--limit N] [--doc GMxxxxx]`.

Stages are added as they are built: refdata, acquire, triage, ocr so far.
"""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb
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
    from carotte.sources.sigeom import load_sigeom_holes

    with connect(s.data_dir) as con:
        n = load_sigeom_holes(con, s.data_dir)
    typer.echo(f"SIGÉOM holes in the AOI: {n}")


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


def _ok_documents(
    con: duckdb.DuckDBPyConnection, doc: list[str], limit: int | None
) -> list[tuple[str, Path]]:
    from carotte.sources.examine import normalize_doc_id

    rows = con.execute(
        "select doc_id, local_path from documents where status = 'ok' order by doc_id"
    ).fetchall()
    wanted = {normalize_doc_id(d) for d in doc}
    out = [(str(d), Path(p)) for d, p in rows if not wanted or d in wanted]
    return out[:limit] if limit is not None else out


@app.command()
def triage(
    doc: list[str] = typer.Option([], "--doc"),
    limit: int | None = typer.Option(None, "--limit"),
) -> None:
    """Classify every page of acquired documents (heuristics only, no model calls)."""
    from carotte.stages.ocr import triage_document

    s = get_settings()
    with connect(s.data_dir) as con:
        for doc_id, path in _ok_documents(con, doc, limit):
            n = triage_document(con, doc_id, path)
            typer.echo(f"{doc_id:<12} {n} pages triaged")


@app.command()
def ocr(
    doc: list[str] = typer.Option([], "--doc"),
    limit: int | None = typer.Option(None, "--limit"),
) -> None:
    """Render page images and store word boxes for pages triage marked as tables/logs."""
    from carotte.stages.ocr import ocr_document

    s = get_settings()
    with connect(s.data_dir) as con:
        for doc_id, path in _ok_documents(con, doc, limit):
            n = ocr_document(con, doc_id, path, s.data_dir)
            typer.echo(f"{doc_id:<12} {n} pages rendered")


@app.command()
def extract(
    doc: list[str] = typer.Option([], "--doc"),
    limit: int | None = typer.Option(None, "--limit", help="Max pages to consider."),
    max_calls: int | None = typer.Option(None, "--max-calls", help="Overrides .env cap."),
    page: list[int] = typer.Option([], "--page", help="Only these page numbers. Repeatable."),
) -> None:
    """Send rendered table/log pages to the model backend (one page per call)."""
    import shutil
    from datetime import UTC, datetime

    from carotte.extract.claude_cli import ClaudeCliBackend
    from carotte.sources.examine import normalize_doc_id
    from carotte.stages.extract import run_extract

    s = get_settings()
    if s.extractor_backend != "claude_cli":
        raise typer.BadParameter(f"backend {s.extractor_backend!r} is not built yet (Phase 2)")
    if shutil.which(s.claude_bin) is None:
        raise typer.BadParameter(
            f"Claude Code CLI not found ({s.claude_bin!r}). Install it, run `claude` once to log "
            "in with your Pro account, or set CLAUDE_BIN in .env."
        )
    workdir = s.claude_workdir.expanduser().resolve()
    if workdir.is_relative_to(Path.cwd().resolve()):
        raise typer.BadParameter("CLAUDE_WORKDIR must be outside the project (CLAUDE.md leak)")
    backend = ClaudeCliBackend(s.claude_bin, workdir, s.data_dir / "usage_ledger.csv")
    cap = s.max_claude_calls_per_run if max_calls is None else max_calls
    with connect(s.data_dir) as con:
        summary = run_extract(
            con, backend, s.data_dir / "extract" / "cache", cap,
            s.claude_model_fast, s.claude_model_strong,
            [normalize_doc_id(d) for d in doc] or None, limit, page or None,
        )  # fmt: skip
    typer.echo(
        f"calls={summary.calls} ok={summary.ok} cached={summary.cached} "
        f"invalid={summary.invalid} errors={summary.errors} already_done={summary.skipped_done} "
        f"stopped={summary.stopped}"
    )
    if summary.resume_at:
        doc_id, resume_page = summary.resume_at
        line = (
            f"- {datetime.now(UTC):%Y-%m-%d %H:%M} UTC: extract stopped ({summary.stopped}) "
            f"at {doc_id} p{resume_page}. Resume: `uv run carotte extract` (done pages skipped)."
        )
        progress = Path("PROGRESS.md")
        text = progress.read_text(encoding="utf-8") if progress.exists() else ""
        if "## Resume log" not in text:
            text += "\n## Resume log\n\n"
        progress.write_text(text.rstrip("\n") + "\n" + line + "\n", encoding="utf-8")
        typer.echo(line)


@app.command()
def normalize(doc: list[str] = typer.Option([], "--doc")) -> None:
    """Turn validated page extractions into hole / lithology / assay / survey tables."""
    from carotte.sources.examine import normalize_doc_id
    from carotte.stages.normalize import normalize_document

    s = get_settings()
    with connect(s.data_dir) as con:
        ids = [normalize_doc_id(d) for d in doc] or [
            str(r[0])
            for r in con.execute(
                "select distinct doc_id from extractions where status = 'ok' order by 1"
            ).fetchall()
        ]
        for doc_id in ids:
            c = normalize_document(con, doc_id)
            typer.echo(f"{doc_id:<12} " + " ".join(f"{k}={v}" for k, v in c.items()))


def _docs_with_rows(con: duckdb.DuckDBPyConnection, doc: list[str]) -> list[str]:
    from carotte.sources.examine import normalize_doc_id

    if doc:
        return [normalize_doc_id(d) for d in doc]
    return [str(r[0]) for r in con.execute("select distinct doc_id from holes order by 1").fetchall()]


@app.command()
def validate(doc: list[str] = typer.Option([], "--doc")) -> None:
    """Flag suspicious rows; never deletes anything."""
    from carotte.stages.validate import validate_document

    s = get_settings()
    with connect(s.data_dir) as con:
        for doc_id in _docs_with_rows(con, doc):
            c = validate_document(con, doc_id)
            typer.echo(f"{doc_id:<12} " + (" ".join(f"{k}={v}" for k, v in c.items()) or "no flags"))


@app.command()
def match(doc: list[str] = typer.Option([], "--doc")) -> None:
    """Link extracted holes to SIGÉOM and compare length, azimuth and dip."""
    from carotte.stages.match import match_document
    from carotte.stages.validate import validate_document

    s = get_settings()
    with connect(s.data_dir) as con:
        if not con.execute("select count(*) from sigeom_holes").fetchone()[0]:  # type: ignore[index]
            raise typer.BadParameter("sigeom_holes is empty: run `carotte refdata` first")
        for doc_id in _docs_with_rows(con, doc):
            c = match_document(con, doc_id)
            if c["proposed_units"]:
                validate_document(con, doc_id)  # rows changed: re-run the rules
            typer.echo(f"{doc_id:<12} " + " ".join(f"{k}={v}" for k, v in c.items()))


@app.command()
def export(
    out: Path = typer.Option(Path("data/export"), "--out"),
    include: str = typer.Option("all", "--include", help="'approved' (approved+edited) or 'all'."),
    doc: list[str] = typer.Option([], "--doc"),
) -> None:
    """Write collar/survey/lithology/assay CSVs, collars.gpkg and metadata.json."""
    from carotte.sources.examine import normalize_doc_id
    from carotte.stages.export import export_all

    if include not in ("approved", "all"):
        raise typer.BadParameter("--include must be 'approved' or 'all'")
    s = get_settings()
    with connect(s.data_dir) as con:
        meta = export_all(
            con, out, "approved" if include == "approved" else "all",
            [normalize_doc_id(d) for d in doc] or None,
        )  # fmt: skip
    typer.echo(f"{out}: " + " ".join(f"{k}={v}" for k, v in meta["rows"].items())
               + f" gpkg_collars={meta['collars_in_geopackage']}")  # fmt: skip


if __name__ == "__main__":
    app()
