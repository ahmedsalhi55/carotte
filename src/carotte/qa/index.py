"""Build and query the Q&A index over the text of every acquired page.

`carotte index` stores page-text chunks in `qa_chunks` and, if the local embedding model is
available in Ollama, their vectors in `qa_embeddings`. Retrieval = BM25 always, plus cosine
similarity on embeddings when present, fused with reciprocal rank fusion. With no embeddings,
retrieval is BM25 alone and says so (`Hit.method`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import duckdb
import httpx

from carotte.log import get_logger
from carotte.pdf import open_pdf
from carotte.qa.bm25 import BM25, rrf
from carotte.qa.text import Chunk, chunk_page, guess_language, tokens

log = get_logger(__name__)
QUERY_PREFIX = "query: "  # arctic-embed v2 expects this prefix on queries, not on documents


class EmbedUnavailableError(RuntimeError):
    pass


@dataclass
class Embedder:
    host: str
    model: str
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 300.0

    def embed(self, texts: list[str]) -> list[list[float]]:
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as c:
                r = c.post(f"{self.host.rstrip('/')}/api/embed", json={"model": self.model, "input": texts})
        except httpx.ConnectError as exc:
            raise EmbedUnavailableError(f"Ollama not reachable at {self.host}") from exc
        if r.status_code == 404:
            raise EmbedUnavailableError(f"embedding model {self.model!r} is not pulled")
        r.raise_for_status()
        vecs = r.json().get("embeddings")
        if not isinstance(vecs, list) or len(vecs) != len(texts):
            raise EmbedUnavailableError("unexpected embedding response")
        return [[float(x) for x in v] for v in vecs]


def build_chunks(con: duckdb.DuckDBPyConnection) -> int:
    """(Re)build qa_chunks from the PDFs' text layer, every page of every acquired report."""
    rows = con.execute("select doc_id, local_path from documents where status = 'ok' order by 1").fetchall()
    chunks: list[Chunk] = []
    for doc_id, path in rows:
        with open_pdf(Path(path)) as pdf:
            for i, page in enumerate(pdf, start=1):
                chunks += chunk_page(str(doc_id), i, page.get_text("text"))
    chunks += hole_cards(con)
    con.execute("delete from qa_chunks")
    if chunks:
        con.executemany(
            "insert into qa_chunks values (?, ?, ?, ?, ?, ?)",
            [(c.chunk_id, c.doc_id, c.page, c.chunk_no, c.text, guess_language(c.text)) for c in chunks],
        )
    return len(chunks)


def hole_cards(con: duckdb.DuckDBPyConnection) -> list[Chunk]:
    """One short text per extracted hole, from the extracted header fields, each value with the
    page it was read from. Lets a question about a hole find its facts even when the page's own
    OCR text is garbled. Cited like any other chunk (report and page)."""
    import json

    rows = con.execute(
        """select h.hole_uid, h.doc_id, h.hole_id_raw, h.company, h.year, h.length_raw, h.length_m,
                  h.azimuth, h.dip, h.depth_unit, h.pages, h.field_provenance, m.sigeom_hole_id
           from holes h left join hole_matches m using (hole_uid)
           where coalesce(m.canonical_uid, h.hole_uid) = h.hole_uid and not h.hole_key like 'UNKNOWN%'"""
    ).fetchall()
    out: list[Chunk] = []
    for _uid, doc, hid, company, year, length_raw, length_m, az, dip, unit, pages, prov_json, sig in rows:
        prov = json.loads(prov_json or "{}")
        first = int((pages or [0])[0] or 0)
        page = int(prov.get("length", {}).get("page") or first)
        parts = [f"Drill hole {hid} (report {doc})"]
        if sig and sig != hid:
            parts.append(f"also written {sig}")
        if company:
            parts.append(f"company: {company} (p. {prov.get('company', {}).get('page', first)})")
        if year:
            parts.append(f"year: {year}")
        if length_raw:
            metres = f" = {length_m:.1f} m" if length_m is not None else ""
            parts.append(f"ultimate depth / length: {length_raw}{metres} (p. {page})")
        if az is not None:
            parts.append(f"azimuth: {az:g}°")
        if dip is not None:
            parts.append(f"dip: {dip:g}°")
        if unit:
            parts.append(f"depths in {unit}")
        parts.append(f"log pages: {', '.join(str(p) for p in pages or [])}")
        out.append(Chunk(str(doc), page, 1000 + len(out), "; ".join(parts) + ". [Extracted record]"))
    return out


def build_embeddings(con: duckdb.DuckDBPyConnection, embedder: Embedder, batch: int = 16) -> int:
    """Embed chunks that have no vector for this model yet. Resumable."""
    todo = con.execute(
        """select c.chunk_id, c.text from qa_chunks c
           left join qa_embeddings e on e.chunk_id = c.chunk_id and e.model = ?
           where e.chunk_id is null order by c.chunk_id""",
        [embedder.model],
    ).fetchall()
    done = 0
    for i in range(0, len(todo), batch):
        part = todo[i : i + batch]
        vecs = embedder.embed([str(t) for _, t in part])
        con.executemany(
            "insert or replace into qa_embeddings values (?, ?, ?)",
            [(cid, embedder.model, v) for (cid, _), v in zip(part, vecs, strict=True)],
        )
        done += len(part)
        if done % 160 == 0:
            log.info("index.embed", done=done, total=len(todo))
    return done


@dataclass
class Hit:
    chunk_id: str
    doc_id: str
    page: int
    text: str
    score: float
    bm25_rank: int | None
    vector_rank: int | None
    method: str  # "hybrid" | "bm25"


_REPORT_REF = re.compile(r"\bGM\s*-?\s*(\d{4,5})(?:\s*-\s*([A-Za-z])\b)?", re.I)


class Retriever:
    """In-memory BM25 over all chunks (a few thousand: milliseconds) + vector search in DuckDB.

    A question that names a report ("GM 13856") is answered from that report only: the reader
    has said where the answer is, and other reports' similar wording must not outrank it.
    """

    def __init__(self, con: duckdb.DuckDBPyConnection, embedder: Embedder | None) -> None:
        self.con = con
        rows = con.execute("select chunk_id, doc_id, page, text from qa_chunks order by chunk_id").fetchall()
        self.ids = [str(r[0]) for r in rows]
        self.meta = {str(r[0]): (str(r[1]), int(r[2]), str(r[3])) for r in rows}
        self.bm25 = BM25([tokens(str(r[3])) for r in rows])
        self.embedder = embedder
        n_vec = 0
        if embedder is not None:
            got = con.execute(
                "select count(*) from qa_embeddings where model = ?", [embedder.model]
            ).fetchone()
            n_vec = int(got[0]) if got else 0
        self.has_vectors = n_vec > 0

    def named_reports(self, question: str) -> set[str]:
        """Indexed reports the question names by number, e.g. 'GM 13856' or 'GM08416-B'."""
        docs = {m[0] for m in self.meta.values()}
        found: set[str] = set()
        for m in _REPORT_REF.finditer(question):
            num, suffix = m[1].zfill(5), (m[2] or "").upper()
            for d in docs:
                dm = re.fullmatch(r"GM (\d{5})(?:-([A-Z]))?", d)
                if dm and dm[1] == num and (not suffix or (dm[2] or "") == suffix):
                    found.add(d)
        return found

    def search(self, question: str, k: int = 8, pool: int = 50) -> list[Hit]:
        only = self.named_reports(question)
        if only:
            scores = self.bm25.scores(tokens(question))
            bm = sorted(
                ((i, v) for i, v in enumerate(scores) if v > 0 and self.meta[self.ids[i]][0] in only),
                key=lambda x: -x[1],
            )[:pool]
        else:
            bm = self.bm25.top(tokens(question), pool)
        bm_ids = [self.ids[i] for i, _ in bm]
        vec_ids: list[str] = []
        method = "bm25"
        if self.has_vectors and self.embedder is not None:
            try:
                qv = self.embedder.embed([QUERY_PREFIX + question])[0]
                vec_ids = [
                    str(r[0])
                    for r in self.con.execute(
                        """select chunk_id from qa_embeddings where model = ?
                           order by list_cosine_similarity(vec, ?::float[]) desc limit ?""",
                        [self.embedder.model, qv, pool],
                    ).fetchall()
                ]
                method = "hybrid"
            except EmbedUnavailableError as exc:
                log.warning("qa.embed_unavailable", error=str(exc))
        if only:
            vec_ids = [c for c in vec_ids if c in self.meta and self.meta[c][0] in only]
        index = {cid: i for i, cid in enumerate(self.ids)}
        rankings = [[index[c] for c in bm_ids]]
        if vec_ids:
            rankings.append([index[c] for c in vec_ids if c in index])
        fused = rrf(rankings)[:k]
        bm_rank = {c: r for r, c in enumerate(bm_ids, start=1)}
        vec_rank = {c: r for r, c in enumerate(vec_ids, start=1)}
        out = []
        for i, score in fused:
            cid = self.ids[i]
            doc, page, text = self.meta[cid]
            out.append(Hit(cid, doc, page, text, score, bm_rank.get(cid), vec_rank.get(cid), method))
        return out
