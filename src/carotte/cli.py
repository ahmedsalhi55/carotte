"""Carotte command line: `carotte <stage> [--doc GM...] [--limit N]`, or `carotte all`.

Stages, in order: refdata, acquire, triage, ocr, extract, normalize, validate, match, export.
Every command is recorded in the local telemetry tables (`carotte status` shows them).
"""

from __future__ import annotations

from pathlib import Path

import typer

from carotte import pipeline
from carotte.config import get_settings
from carotte.log import configure_logging
from carotte.pipeline import PipelineError, StageResult
from carotte.store import connect
from carotte.telemetry import track

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)
DEFAULT_LIST = Path("sample_data/recon_sample.csv")

DocOpt = typer.Option([], "--doc", help="Report number, e.g. 'GM 04429'. Repeatable.")
LimitOpt = typer.Option(None, "--limit", help="Process at most N documents.")


@app.callback()
def _main(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    configure_logging("DEBUG" if verbose else "INFO")


def _print(res: StageResult) -> None:
    for line in res.lines:
        typer.echo(line)
    for err in res.errors:
        typer.secho(err, fg=typer.colors.RED, err=True)


def _fail(exc: Exception) -> None:
    typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
    raise typer.Exit(code=2)


@app.command()
def refdata() -> None:
    """Download SIGÉOM reference datasets and load the AOI drill holes."""
    from carotte import aoi
    from carotte.http import PoliteClient
    from carotte.sources.sigeom import DATASETS, fetch_dataset, load_sigeom_holes

    s = get_settings()
    aoi.write(s.data_dir / "aoi.geojson")
    with connect(s.data_dir) as con, track(con, "refdata") as run:
        with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:
            for ds in DATASETS.values():
                fetch_dataset(c, ds, s.data_dir)
        n = load_sigeom_holes(con, s.data_dir)
        run.event("refdata", "done", detail={"sigeom_holes": n})
    typer.echo(f"SIGÉOM holes in the AOI: {n}")


@app.command()
def acquire(
    doc: list[str] = DocOpt,
    doc_list: Path | None = typer.Option(None, "--list", help="CSV with a doc_id column."),
    limit: int | None = LimitOpt,
) -> None:
    """Download main report PDFs from EXAMINE (politely) and record them in the manifest."""
    ids = list(doc) + (pipeline.read_doc_list(doc_list) if doc_list else [])
    ids = ids[:limit] if limit is not None else ids
    if not ids:
        raise typer.BadParameter("give --doc or --list")
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "acquire", {"docs": ids}) as run:
        _print(pipeline.acquire(con, s, run, ids))


@app.command()
def triage(doc: list[str] = DocOpt, limit: int | None = LimitOpt) -> None:
    """Classify every page (keyword heuristics only, no model calls)."""
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "triage", {"doc": doc, "limit": limit}) as run:
        _print(pipeline.triage(con, s, run, pipeline.acquired_docs(con, doc, limit)))


@app.command()
def ocr(
    doc: list[str] = DocOpt,
    limit: int | None = LimitOpt,
    queued: bool = typer.Option(False, "--queued", help="Only pages chosen by `carotte select`."),
) -> None:
    """Render page images and store word boxes for pages that triage marked as tables/logs."""
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "ocr", {"doc": doc, "limit": limit, "queued": queued}) as run:
        _print(pipeline.ocr(con, s, run, pipeline.acquired_docs(con, doc, limit), queued))


@app.command()
def extract(
    doc: list[str] = DocOpt,
    limit: int | None = typer.Option(None, "--limit", help="Consider at most N pages."),
    max_calls: int | None = typer.Option(None, "--max-calls", help="Overrides MAX_CLAUDE_CALLS_PER_RUN."),
    page: list[int] = typer.Option([], "--page", help="Only these page numbers. Repeatable."),
    queued: bool = typer.Option(False, "--queued", help="Only pages chosen by `carotte select`."),
) -> None:
    """Send rendered table/log pages to the model backend, one page per call."""
    from carotte.sources.examine import normalize_doc_id

    s = get_settings()
    ids = [normalize_doc_id(d) for d in doc] or None
    args = {"doc": doc, "limit": limit, "max_calls": max_calls, "page": page, "backend": s.extractor_backend}
    try:
        with connect(s.data_dir) as con, track(con, "extract", args) as run:
            _print(pipeline.extract(con, s, run, ids, max_calls, limit, page or None, queued))
    except PipelineError as exc:
        _fail(exc)


@app.command()
def select(
    doc: list[str] = DocOpt,
    doc_list: Path | None = typer.Option(None, "--list", help="CSV with a doc_id column."),
    per_report: int = typer.Option(2, "--per-report", help="Holes to extract per report."),
    max_pages: int = typer.Option(4, "--max-pages", help="Pages per hole at most."),
) -> None:
    """Choose the pages of a few SIGÉOM-listed holes per report for extraction (ADR-016)."""
    from carotte.stages.select import fill_queue

    ids = list(doc) + (pipeline.read_doc_list(doc_list) if doc_list else [])
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "select", {"docs": len(ids)}) as run:
        ids = pipeline.acquired_docs(con, ids)
        c = fill_queue(con, ids, per_report, max_pages)
        run.event("select", "done", detail=c)
    typer.echo(" ".join(f"{k}={v}" for k, v in c.items()))


@app.command()
def normalize(doc: list[str] = DocOpt) -> None:
    """Turn validated page extractions into hole / lithology / assay / survey tables."""
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "normalize", {"doc": doc}) as run:
        _print(pipeline.normalize(con, s, run, pipeline.docs_with(con, "extractions", doc)))


@app.command()
def validate(doc: list[str] = DocOpt) -> None:
    """Flag suspicious rows; never deletes anything."""
    s = get_settings()
    with connect(s.data_dir) as con, track(con, "validate", {"doc": doc}) as run:
        _print(pipeline.validate(con, s, run, pipeline.docs_with(con, "holes", doc)))


@app.command()
def match(doc: list[str] = DocOpt) -> None:
    """Link extracted holes to SIGÉOM and compare length, azimuth and dip."""
    s = get_settings()
    try:
        with connect(s.data_dir) as con, track(con, "match", {"doc": doc}) as run:
            _print(pipeline.match(con, s, run, pipeline.docs_with(con, "holes", doc)))
    except PipelineError as exc:
        _fail(exc)


@app.command()
def export(
    out: Path = typer.Option(Path("data/export"), "--out"),
    include: str = typer.Option("all", "--include", help="'approved' (approved + edited) or 'all'."),
    doc: list[str] = DocOpt,
) -> None:
    """Write collar/survey/lithology/assay CSVs, collars.gpkg and metadata.json."""
    from carotte.sources.examine import normalize_doc_id

    if include not in ("approved", "all"):
        raise typer.BadParameter("--include must be 'approved' or 'all'")
    s = get_settings()
    ids = [normalize_doc_id(d) for d in doc] or None
    with connect(s.data_dir) as con, track(con, "export", {"out": str(out), "include": include}) as run:
        _print(pipeline.export(con, s, run, out, include, ids))


@app.command(name="all")
def run_all(
    doc_list: Path = typer.Option(DEFAULT_LIST, "--list", help="CSV with a doc_id column."),
    limit: int | None = LimitOpt,
    max_calls: int | None = typer.Option(None, "--max-calls", help="Overrides MAX_CLAUDE_CALLS_PER_RUN."),
) -> None:
    """Run every stage on the first N documents of a list (reference data must exist)."""
    s = get_settings()
    ids = pipeline.read_doc_list(doc_list)
    ids = ids[:limit] if limit is not None else ids
    try:
        with connect(s.data_dir) as con, track(con, "all", {"list": str(doc_list), "limit": limit}) as run:
            _print(pipeline.acquire(con, s, run, ids))
            docs = pipeline.acquired_docs(con, ids)
            for stage in (pipeline.triage, pipeline.ocr):
                _print(stage(con, s, run, docs))
            _print(pipeline.extract(con, s, run, docs, max_calls))
            with_rows = pipeline.docs_with(con, "extractions", [])
            with_rows = [d for d in with_rows if d in docs]
            for stage in (pipeline.normalize, pipeline.validate, pipeline.match):
                _print(stage(con, s, run, with_rows))
            _print(pipeline.export(con, s, run, Path("data/export"), "all", None))
    except PipelineError as exc:
        _fail(exc)


@app.command()
def tiles() -> None:
    """Pre-fetch the geology base-map tiles for the AOI (SIGÉOM WMS, CC-BY 4.0), politely."""
    from carotte.http import PoliteClient
    from carotte.sources import wms

    s = get_settings()
    todo = [t for t in wms.aoi_tiles() if not wms.tile_path(s.data_dir / "cache", *t).exists()]
    typer.echo(
        f"{len(wms.aoi_tiles())} tiles for the AOI, {len(todo)} to fetch (1 every {s.http_min_interval_s} s)"
    )
    with PoliteClient(s.user_agent, s.data_dir / "cache" / "http", s.http_min_interval_s) as c:
        for i, (z, x, y) in enumerate(todo, 1):
            wms.get_tile(c, s.data_dir / "cache", z, x, y)
            if i % 20 == 0:
                typer.echo(f"  {i}/{len(todo)}")
    typer.echo("done")


@app.command()
def translate(
    doc: list[str] = DocOpt,
    limit: int | None = typer.Option(None, "--limit", help="Translate at most N descriptions."),
) -> None:
    """Translate French lithology descriptions to English with the local Ollama text model."""
    from carotte.sources.examine import normalize_doc_id
    from carotte.translate import OllamaTranslator, translate_missing

    s = get_settings()
    tr = OllamaTranslator(s.ollama_host, s.ollama_model, s.data_dir / "usage_ledger.csv")
    with connect(s.data_dir) as con, track(con, "translate", {"doc": doc, "limit": limit}) as run:
        c = translate_missing(con, tr, [normalize_doc_id(d) for d in doc] or None, limit)
        run.event("translate", "done", detail=c)
    typer.echo(" ".join(f"{k}={v}" for k, v in c.items()) + f" (model {s.ollama_model})")


@app.command()
def index(
    embed: bool = typer.Option(True, "--embed/--no-embed", help="Also compute local embeddings."),
) -> None:
    """Build the Q&A index: page-text chunks (BM25) and local multilingual embeddings."""
    from carotte.qa.index import EmbedUnavailableError, build_chunks, build_embeddings
    from carotte.qa.service import make_index_embedder
    from carotte.qa.sql import ensure_views

    s = get_settings()
    with connect(s.data_dir) as con, track(con, "index", {"embed": embed}) as run:
        ensure_views(con)
        n = build_chunks(con)
        typer.echo(f"{n} chunks indexed for BM25")
        done = 0
        if embed:
            try:
                done = build_embeddings(con, make_index_embedder(s))
                typer.echo(f"{done} chunks embedded with {s.ollama_embed_model}")
            except EmbedUnavailableError as exc:
                typer.secho(
                    f"embeddings skipped: {exc}. Retrieval will use BM25 only.", fg=typer.colors.YELLOW
                )
        run.event("index", "done", detail={"chunks": n, "embedded": done})


@app.command()
def ask(question: str = typer.Argument(..., help="A question in English or French.")) -> None:
    """Answer a question from the indexed reports and extracted tables, with citations."""
    from carotte.qa.answer import ask as answer
    from carotte.qa.index import Retriever
    from carotte.qa.service import make_embedder, make_llm

    s = get_settings()
    with connect(s.data_dir) as con:
        a = answer(question, con, Retriever(con, make_embedder(s)), make_llm(s))
    typer.echo(a.answer)
    for c in a.citations:
        typer.echo(f"  [{c.doc_id}, p. {c.page}] {c.snippet}")
    if a.sql:
        typer.echo(f"SQL: {a.sql}")
    typer.echo(f"({a.mode}; retrieval {a.retrieval or '-'}; {a.backend}{'; ' + a.note if a.note else ''})")


@app.command(name="qa-eval")
def qa_eval(
    answers: bool = typer.Option(True, "--answers/--no-answers", help="Also generate answers."),
    bm25_only: bool = typer.Option(False, "--bm25-only", help="Ignore embeddings (for comparison)."),
    out: Path = typer.Option(Path("eval/qa_results.json"), "--out"),
) -> None:
    """Score Q&A on eval/qa_testset.json: retrieval hit@k, cited and correct answers, not-found."""
    from carotte.qa.evaluate import run
    from carotte.qa.index import Retriever
    from carotte.qa.service import make_embedder, make_llm

    s = get_settings()
    with connect(s.data_dir) as con, track(con, "qa-eval", {"answers": answers}) as tr:
        embedder = None if bm25_only else make_embedder(s)
        if not bm25_only and embedder is None:
            from carotte.qa.service import make_index_embedder

            embedder = make_index_embedder(s)  # qa-eval measures hybrid unless --bm25-only
        r = run(con, Retriever(con, embedder), make_llm(s) if answers else None, out=out)
        tr.event("qa-eval", "done", detail=r["overall"])
    typer.echo(f"retrieval: {r['retrieval_method']}   answers: {r['answer_backend'] or '-'}")
    for scope, vals in [("overall", r["overall"]), *[(f"  {k}", v) for k, v in r["by_language"].items()]]:
        typer.echo(f"{scope:<10} " + "  ".join(f"{k}={v}" for k, v in vals.items()))


@app.command(name="gold-select")
def gold_select(target: int = typer.Option(30, "--target", help="Number of gold holes (25-40).")) -> None:
    """Choose the gold-set holes (stratified by era and scan quality) for human verification."""
    from carotte.evaluation import select_gold

    s = get_settings()
    with connect(s.data_dir) as con:
        chosen = select_gold(con, target=target)
        n = con.execute("select count(*) from gold_holes").fetchone()
    typer.echo(f"gold holes selected: {len(chosen)} (table holds {n[0] if n else 0})")


@app.command(name="eval")
def run_eval() -> None:
    """Compute every metric (eval/results.json): SIGÉOM checks, gold-set accuracy, operations."""
    from carotte.evaluation import evaluate

    s = get_settings()
    with connect(s.data_dir) as con, track(con, "eval") as run:
        r = evaluate(con, s.data_dir / "usage_ledger.csv")
        run.event("eval", "done", detail={"status": r["status"], "gold": r["gold_holes"]})
    typer.echo(f"status: {r['status']} (gold holes verified {r['gold_verified']}/{r['gold_holes']})")
    for section in ("sigeom_checks", "field_metrics", "operational"):
        typer.echo(f"\n{section}")
        for m in r[section]:
            v = "—" if m["value"] is None else f"{m['value']}{m['unit']}"
            typer.echo(f"  {m['name']:<58} {v:>12}  n={m['n']}  {m['note']}")


@app.command(name="bench-extract")
def bench_extract(
    limit: int = typer.Option(10, "--limit", help="Number of reference pages (earliest first)."),
    doc: list[str] | None = typer.Option(None, "--doc", help="Limit to these reports."),
    reference: str = typer.Option("claude_cli", "--reference", help="Backend whose pages are the reference."),
    out: Path = typer.Option(Path("eval/local_backend.json"), "--out"),
    num_ctx: int = typer.Option(16384, "--num-ctx", help="Ollama context window; smaller fits a small GPU."),
) -> None:
    """Run the local Ollama vision model on pages the reference backend already read, and measure
    agreement. Results go to `bench_extractions` and eval/local_backend.json, never to the
    production extractions (so backends are never mixed)."""
    from carotte.benchmark import run_bench, write_report
    from carotte.extract.base import BackendUnavailableError
    from carotte.extract.ollama import OllamaBackend

    s = get_settings()
    backend = OllamaBackend(
        s.ollama_host, s.ollama_vision_model, s.data_dir / "usage_ledger.csv", num_ctx=num_ctx
    )
    try:
        report = run_bench(
            lambda: connect(s.data_dir), backend, s.ollama_vision_model, reference, limit, doc or None
        )
    except BackendUnavailableError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(2) from exc
    result = write_report(report, out)
    with connect(s.data_dir) as con, track(con, "bench-extract", {"limit": limit}) as tr:
        tr.event("bench-extract", "done", detail=result["summary"])
    typer.echo(f"{s.ollama_vision_model} vs {reference} on {len(report.pages)} pages -> {out}")
    for k, v in result["summary"].items():
        typer.echo(f"  {k:<40} {v}")


@app.command()
def demo(out: Path = typer.Option(Path("web/public/demo"), "--out")) -> None:
    """Snapshot the app's data for a read-only public demo (no backend, no scans)."""
    from carotte.demo import build_demo

    counts = build_demo(get_settings(), out)
    typer.echo(f"{out}: " + " ".join(f"{k}={v}" for k, v in counts.items()))
    typer.echo("Build the demo app with: cd web && NEXT_PUBLIC_DEMO=1 npm run build")


@app.command()
def status() -> None:
    """Show what is in the store: documents, pages, holes, flags, checks, recent runs."""
    import json

    from carotte.telemetry import summary

    s = get_settings()
    with connect(s.data_dir) as con:
        typer.echo(json.dumps(summary(con), indent=2, default=str, ensure_ascii=False))


if __name__ == "__main__":
    app()
