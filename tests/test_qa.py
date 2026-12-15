"""Q&A: tokens, BM25, fusion, SQL guard, answers with citations (models faked)."""

from __future__ import annotations

import json
from typing import Any

import duckdb
import pytest

from carotte.qa.answer import NOT_FOUND, answer_documents, ask, looks_quantitative
from carotte.qa.bm25 import BM25, rrf
from carotte.qa.index import Retriever
from carotte.qa.sql import UnsafeSqlError, check_sql, ensure_views, run_sql
from carotte.qa.text import chunk_page, fold, guess_language, tokens
from carotte.stages.normalize import normalize_document
from carotte.store import init_schema
from tests.test_normalize_stage import header, lith, page

# --- text and ranking -------------------------------------------------------------------


def test_fold_and_tokens() -> None:
    assert fold("Géologie 1,25") == "geologie 1.25"
    assert "l814a" in tokens("trou L-81-4A")  # identifier kept whole
    assert "an1" in tokens("hole AN-1")
    assert "the" not in tokens("the depth of the hole")
    assert tokens("veines") == tokens("veine") == ["veine"]


def test_guess_language() -> None:
    assert guess_language("Quelle est la profondeur du sondage ?") == "fr"
    assert guess_language("What is the depth of the hole?") == "en"


def test_chunks_overlap_and_cover_text() -> None:
    text = " ".join(f"w{i}" for i in range(800))
    chunks = chunk_page("GM 1", 3, text, size=1000, overlap=200)
    assert len(chunks) > 1 and chunks[0].chunk_id == "GM 1|3|0"
    assert chunks[0].text.split()[0] == "w0" and chunks[-1].text.split()[-1] == "w799"


def test_bm25_prefers_rare_matching_terms() -> None:
    docs = [
        tokens("casing core lost tuff"),
        tokens("quartz tourmaline vein with pyrite"),
        tokens("tuff tuff tuff"),
    ]
    top = BM25(docs).top(tokens("tourmaline vein"), 3)
    assert top[0][0] == 1 and all(i != 0 for i, _ in top)


def test_rrf_rewards_agreement() -> None:
    fused = rrf([[1, 2, 3], [2, 1, 4]])
    assert [i for i, _ in fused[:2]] in ([1, 2], [2, 1]) and fused[0][1] > dict(fused)[3]


# --- SQL guard --------------------------------------------------------------------------


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    init_schema(c)
    payload = page([header("L-81-4A", length="459'", company="Belmoral Mines")], unit="ft",
                   lithology=[lith("0", "71", desc="Casing")])  # fmt: skip
    c.execute(
        "insert into extractions values ('GM 37630', 11, 'claude_cli', 'sonnet', 'v', 'k', 'ok', ?, "
        "null, false, current_timestamp)",
        [json.dumps(payload)],
    )
    normalize_document(c, "GM 37630")
    ensure_views(c)
    c.execute(
        "insert into qa_chunks values ('GM 37630|11|0', 'GM 37630', 11, 0, "
        "'DIAMOND DRILL RECORD PROPERTY Belmoral Mines Ltd. HOLE NO. L-81-4A ULTIMATE DEPTH 459', 'en'), "
        "('GM 51295|4|0', 'GM 51295', 4, 0, 'La propriete BOURLAMAQUE represente 24 claims miniers', 'fr')"
    )
    return c


@pytest.mark.parametrize(
    "sql",
    [
        "delete from holes",
        "select * from holes",  # not a Q&A view
        "select * from read_csv('/etc/passwd')",
        "select 1; select 2",
        "attach 'x.db' as x",
        "select * from qa_holes; drop table holes",
        "copy qa_holes to '/tmp/x.csv'",
    ],
)
def test_unsafe_sql_is_refused(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    with pytest.raises(UnsafeSqlError):
        check_sql(con, sql)


def test_safe_sql_runs_in_rolled_back_transaction(con: duckdb.DuckDBPyConnection) -> None:
    res = run_sql(con, "with t as (select hole_id, length_m, report, page from qa_holes) select * from t;")
    assert res.columns == ["hole_id", "length_m", "report", "page"]
    assert res.rows[0][0] == "L-81-4A" and res.rows[0][1] == pytest.approx(139.9032)


# --- answers ----------------------------------------------------------------------------


class FakeLlm:
    name, model = "fake", "m"

    def __init__(self, outputs: list[dict[str, Any]]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[str, str]] = []

    def json(self, system: str, user: str, schema: dict[str, Any], purpose: str) -> dict[str, Any]:
        self.calls.append((purpose, user))
        return self.outputs.pop(0)


def test_answer_cites_only_retrieved_passages(con: duckdb.DuckDBPyConnection) -> None:
    llm = FakeLlm([{"found": True, "answer": "Belmoral Mines, 459 ft.", "citations": [1, 7]}])
    a = answer_documents("Which company drilled hole L-81-4A?", Retriever(con, None), llm)
    assert a.mode == "documents" and [(c.doc_id, c.page) for c in a.citations] == [("GM 37630", 11)]
    assert a.retrieval == "bm25"


def test_no_valid_citation_means_not_found(con: duckdb.DuckDBPyConnection) -> None:
    llm = FakeLlm([{"found": True, "answer": "Probably 500 m.", "citations": []}])
    a = answer_documents(
        "Combien de claims miniers la propriété Bourlamaque comprend-elle ?", Retriever(con, None), llm
    )
    assert a.mode == "not_found" and a.answer == NOT_FOUND["fr"]


def test_numeric_question_goes_to_sql_and_shows_it(con: duckdb.DuckDBPyConnection) -> None:
    llm = FakeLlm([
        {"sql": "select hole_id, length_m, report, page from qa_holes where length_m > 100", "reason": "ok"},
        {"answer": "L-81-4A is 139.9 m long."},
    ])  # fmt: skip
    assert looks_quantitative("Which holes are longer than 100 m?")
    a = ask("Which holes are longer than 100 m?", con, Retriever(con, None), llm)
    assert a.mode == "sql" and a.sql and "qa_holes" in a.sql
    assert [(c.doc_id, c.page) for c in a.citations] == [("GM 37630", 11)]


def test_refused_sql_falls_back_to_documents(con: duckdb.DuckDBPyConnection) -> None:
    llm = FakeLlm([
        {"sql": "delete from holes", "reason": "bad"},
        {"found": False, "answer": "", "citations": []},
    ])  # fmt: skip
    a = ask("How many holes are deeper than 400 m?", con, Retriever(con, None), llm)
    assert a.mode == "not_found" and a.sql == "delete from holes" and "refused" in a.note
    assert con.execute("select count(*) from holes").fetchone() == (1,)  # nothing was deleted


def test_aggregate_answers_cite_the_rows_behind_them(con: duckdb.DuckDBPyConnection) -> None:
    llm = FakeLlm([
        {"sql": "SELECT COUNT(*) AS n FROM qa_holes WHERE length_m > 100", "reason": "ok"},
        {"answer": "1 hole."},
    ])  # fmt: skip
    a = ask("How many holes are longer than 100 m?", con, Retriever(con, None), llm)
    assert a.mode == "sql" and a.rows == [[1]]
    assert [(c.doc_id, c.page) for c in a.citations] == [("GM 37630", 11)]


def test_provenance_sql_only_for_simple_queries() -> None:
    from carotte.qa.sql import provenance_sql

    assert provenance_sql("select count(*) from qa_holes where length_m > 150") == (
        "select distinct report, page from qa_holes where length_m > 150 order by report, page"
    )
    assert provenance_sql("select report, count(*) from qa_assays group by report") is None
    assert provenance_sql("select count(*) from holes") is None


def test_question_naming_a_report_searches_only_that_report() -> None:
    c = duckdb.connect()
    init_schema(c)
    c.execute(
        "insert into qa_chunks values "
        "('GM 13856|2|0', 'GM 13856', 2, 0, 'sondages du ministere canton Senneville', 'fr'), "
        "('GM 62354|49|0', 'GM 62354', 49, 0, 'sondages du ministere canton Vassan', 'fr'), "
        "('GM 08416-B|3|0', 'GM 08416-B', 3, 0, 'canton Bourlamaque', 'fr')"
    )
    r = Retriever(c, None)
    q = "Dans quel canton se trouvent les sondages du ministère des Mines du rapport GM 13856 ?"
    assert r.named_reports(q) == {"GM 13856"}
    assert {h.doc_id for h in r.search(q)} == {"GM 13856"}
    assert r.named_reports("hole S-2-9 in GM08416-B") == {"GM 08416-B"}
    assert r.named_reports("in GM 8416") == {"GM 08416-B"}  # no suffix given: any part of the report
    assert len({h.doc_id for h in r.search("canton sondages")}) > 1  # no report named: all reports
