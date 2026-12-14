"""Local translation: cache, ledger and labelling (Ollama faked)."""

from __future__ import annotations

import json
from pathlib import Path

import duckdb
import httpx

from carotte.ledger import read as read_ledger
from carotte.stages.normalize import normalize_document
from carotte.store import init_schema
from carotte.translate import OllamaTranslator, lookup, translate_missing
from tests.test_normalize_stage import header, lith, page


def _con() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    init_schema(con)
    payload = page(
        [header("817-24")], unit="'", lithology=[lith("0", "10", desc="Laves coussinées")], lang="fr"
    )
    con.execute(
        "insert into extractions values ('GM 1', 4, 'claude_cli', 'sonnet', 'v', 'k', 'ok', ?, null, false, "
        "current_timestamp)",
        [json.dumps(payload)],
    )
    normalize_document(con, "GM 1")
    return con


def test_translate_once_and_lookup(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"message": {"content": "Pillowed lavas"}, "eval_count": 5})

    con = _con()
    tr = OllamaTranslator(
        "http://o.test", "qwen3:4b", tmp_path / "l.csv", transport=httpx.MockTransport(handler)
    )
    assert translate_missing(con, tr)["translated"] == 1
    assert translate_missing(con, tr)["translated"] == 0  # cached: never translated twice
    assert calls["n"] == 1
    assert lookup(con, ["Laves coussinées"]) == {"Laves coussinées": ("Pillowed lavas", "qwen3:4b")}
    row = read_ledger(tmp_path / "l.csv")[0]
    assert row["purpose"] == "translate" and row["backend"] == "ollama"
    # the original is never modified
    assert con.execute("select description_raw from lithology").fetchone() == ("Laves coussinées",)
