"""Machine translation of French lithology descriptions with the local text model (Ollama).

- Only rows from pages the extraction marked French (or mixed) are translated.
- The original stays untouched; the translation is stored in `translations`, keyed by a hash
  of the source text and the model, so re-runs of the pipeline never translate twice.
- Each call is logged in the usage ledger (backend ollama, purpose translate).
- Everywhere it is shown or exported, it is labelled as a machine translation with its model.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import httpx

from carotte.ledger import LedgerRow
from carotte.ledger import append as ledger_append
from carotte.log import get_logger

log = get_logger(__name__)

SYSTEM = (
    "You translate French geological drill-log descriptions into English for a geologist. "
    "Keep rock names, mineral abbreviations, codes, numbers, angles and units exactly as written. "
    "Do not add or explain anything. Output only the English translation."
)

SCHEMA = """
create table if not exists translations (
    source_hash varchar not null,
    target_lang varchar not null,
    model       varchar not null,
    source_text varchar,
    translated  varchar,
    created_at  timestamptz,
    primary key (source_hash, target_lang, model)
);
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()[:24]


@dataclass
class OllamaTranslator:
    host: str
    model: str
    ledger_path: Path
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 120.0

    def translate(self, text: str, doc_id: str, page: int | None) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "options": {"temperature": 0},
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": text}],
        }
        t0 = time.monotonic()
        ok, err = False, ""
        data: dict[str, Any] = {}
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as c:
                r = c.post(f"{self.host.rstrip('/')}/api/chat", json=body)
            data = r.json() if r.content else {}
            if r.status_code != 200:
                err = f"HTTP {r.status_code}: {data.get('error')}"
                raise RuntimeError(err)
            out = str((data.get("message") or {}).get("content", "")).strip()
            if not out:
                err = "empty translation"
                raise RuntimeError(err)
            ok = True
            return out
        finally:
            ledger_append(
                LedgerRow(
                    backend="ollama", model=self.model, doc_id=doc_id, page=page, purpose="translate",
                    duration_s=round(time.monotonic() - t0, 2), ok=ok,
                    input_tokens=data.get("prompt_eval_count"), output_tokens=data.get("eval_count"),
                    num_turns=1, error=err,
                ),
                self.ledger_path,
            )  # fmt: skip


def french_rows(
    con: duckdb.DuckDBPyConnection, doc_ids: list[str] | None = None
) -> list[tuple[str, int, str]]:
    """(doc_id, page, description) for lithology rows on pages extracted as French or mixed."""
    sql = """
        select distinct l.doc_id, l.page, l.description_raw
        from lithology l
        join extractions e on e.doc_id = l.doc_id and e.page = l.page and e.status = 'ok'
        where l.description_raw is not null and length(trim(l.description_raw)) > 0
          and (e.payload->>'$.language') in ('fr', 'mixed')"""
    params: list[object] = []
    if doc_ids:
        sql += " and list_contains(?, l.doc_id)"
        params.append(doc_ids)
    return [(str(d), int(p), str(t)) for d, p, t in con.execute(sql + " order by 1, 2", params).fetchall()]


def translate_missing(
    con: duckdb.DuckDBPyConnection, translator: OllamaTranslator, doc_ids: list[str] | None = None,
    limit: int | None = None,
) -> dict[str, int]:  # fmt: skip
    con.execute(SCHEMA)
    done = {
        str(r[0])
        for r in con.execute(
            "select source_hash from translations where target_lang = 'en' and model = ?", [translator.model]
        ).fetchall()
    }
    todo: dict[str, tuple[str, int, str]] = {}
    for doc_id, page, text in french_rows(con, doc_ids):
        h = text_hash(text)
        if h not in done and h not in todo:
            todo[h] = (doc_id, page, text)
    items = list(todo.items())[:limit] if limit is not None else list(todo.items())
    counts = {"translated": 0, "failed": 0, "already_done": len(done)}
    for h, (doc_id, page, text) in items:
        try:
            out = translator.translate(text, doc_id, page)
        except (httpx.HTTPError, RuntimeError) as exc:
            counts["failed"] += 1
            log.warning("translate.failed", doc_id=doc_id, page=page, error=str(exc))
            continue
        con.execute(
            "insert or replace into translations values (?, 'en', ?, ?, ?, ?)",
            [h, translator.model, text, out, datetime.now(UTC)],
        )
        counts["translated"] += 1
    return counts


def lookup(con: duckdb.DuckDBPyConnection, texts: list[str]) -> dict[str, tuple[str, str]]:
    """source text -> (English translation, model). Latest model wins if several exist."""
    con.execute(SCHEMA)
    hashes = {text_hash(t): t for t in texts if t and t.strip()}
    if not hashes:
        return {}
    rows = con.execute(
        "select source_hash, translated, model from translations "
        "where target_lang = 'en' and list_contains(?, source_hash) order by created_at",
        [list(hashes)],
    ).fetchall()
    return {hashes[str(h)]: (str(tr), str(m)) for h, tr, m in rows}
