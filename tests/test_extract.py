"""claude_cli adapter and extract stage, with the `claude` subprocess faked."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import duckdb
import pytest

from carotte.extract.claude_cli import (
    BackendError,
    ClaudeCliBackend,
    CompletedRun,
    PageRequest,
    UsageLimitError,
    child_env,
)
from carotte.ledger import read as read_ledger
from carotte.schemas.extraction import PageExtraction, page_extraction_json_schema
from carotte.stages.extract import cache_key, choose_model, run_extract
from carotte.store import SCHEMA

PAGE = {
    "page_kind": "drill_log",
    "language": "en",
    "holes": [],
    "depth_unit": {"unit_raw": "Ft.", "evidence_text": "DEPTH FEET", "inferred": False},
    "lithology": [
        {
            "hole_id_raw": "S-2-9",
            "from_raw": "0.0",
            "to_raw": "45.0",
            "rock_code_raw": None,
            "description_raw": "Casing.",
            "evidence_text": "0.0 -- 45.0 --- Casing.",
            "legible": True,
            "confidence": "high",
            "note": None,
        }
    ],
    "assays": [],
    "surveys": [],
    "page_notes": None,
}


def ok_output(structured: dict[str, Any] | None = PAGE) -> str:
    out: dict[str, Any] = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "result": "",
        "num_turns": 2,
        "total_cost_usd": 0.0123,
        "usage": {"input_tokens": 3100, "output_tokens": 420, "cache_read_input_tokens": 900},
    }
    if structured is not None:
        out["structured_output"] = structured
    return json.dumps(out)


class FakeRunner:
    def __init__(self, outputs: list[CompletedRun]) -> None:
        self.outputs = outputs
        self.calls: list[tuple[list[str], Path, dict[str, str]]] = []

    def __call__(
        self, argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
    ) -> CompletedRun:
        # the image must be present in the work dir while the CLI runs
        assert any((cwd / a.split("./", 1)[1].split("\n")[0]).exists() for a in argv if "./" in a)
        self.calls.append((list(argv), cwd, dict(env)))
        return self.outputs.pop(0)


@pytest.fixture
def png(tmp_path: Path) -> Path:
    p = tmp_path / "p0013.png"
    p.write_bytes(b"\x89PNG fake")
    return p


def backend(tmp_path: Path, runner: FakeRunner) -> ClaudeCliBackend:
    return ClaudeCliBackend(
        claude_bin="claude",
        workdir=tmp_path / "work",
        ledger_path=tmp_path / "ledger.csv",
        runner=runner,
    )


def test_argv_is_safe_and_complete(tmp_path: Path, png: Path) -> None:
    runner = FakeRunner([CompletedRun(0, ok_output(), "")])
    resp = backend(tmp_path, runner).extract_page(
        PageRequest("GM 08416-B", 13, png, "txt", "haiku")
    )
    argv, cwd, _ = runner.calls[0]
    assert "--bare" not in argv
    assert argv[argv.index("--tools") + 1] == "Read"
    assert argv[argv.index("--model") + 1] == "haiku"
    assert json.loads(argv[argv.index("--json-schema") + 1]) == page_extraction_json_schema()
    assert "--no-session-persistence" in argv and "--max-turns" in argv
    assert cwd == tmp_path / "work"  # outside any project directory in real runs
    assert not (cwd / "page_0013.png").exists()  # copy cleaned up
    assert resp.structured == PAGE


def test_child_env_never_has_api_key() -> None:
    env = child_env({"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-x"})
    assert "ANTHROPIC_API_KEY" not in env and env["PATH"] == "/bin"


def test_child_env_drops_parent_session_vars_but_keeps_user_auth() -> None:
    env = child_env(
        {
            "PATH": "/bin",
            "CLAUDECODE": "1",
            "CLAUDE_CODE_SIMPLE": "1",
            "CLAUDE_CODE_SESSION_ID": "abc",
            "CLAUDE_AGENT_SDK_VERSION": "x",
            "CLAUDE_DESKTOP_STARTED_PATH": "/p",
            "CLAUDE_CODE_OAUTH_TOKEN": "user-token",
            "CLAUDE_CONFIG_DIR": "/home/u/.claude",
        }
    )
    assert env == {
        "PATH": "/bin",
        "CLAUDE_CODE_OAUTH_TOKEN": "user-token",
        "CLAUDE_CONFIG_DIR": "/home/u/.claude",
    }


def test_ledger_row_has_usage(tmp_path: Path, png: Path) -> None:
    runner = FakeRunner([CompletedRun(0, ok_output(), "")])
    backend(tmp_path, runner).extract_page(PageRequest("GM 1", 2, png, "", "sonnet"))
    (row,) = read_ledger(tmp_path / "ledger.csv")
    assert row["backend"] == "claude_cli" and row["ok"] == "True"
    assert row["input_tokens"] == "3100" and row["output_tokens"] == "420"
    assert row["cache_read_tokens"] == "900" and row["num_turns"] == "2"


def test_missing_structured_output_is_an_error(tmp_path: Path, png: Path) -> None:
    runner = FakeRunner([CompletedRun(0, ok_output(structured=None), "")])
    with pytest.raises(BackendError):
        backend(tmp_path, runner).extract_page(PageRequest("GM 1", 2, png, "", "haiku"))
    (row,) = read_ledger(tmp_path / "ledger.csv")
    assert row["ok"] == "False"


def test_usage_limit_raises(tmp_path: Path, png: Path) -> None:
    out = json.dumps({"is_error": True, "result": "Claude usage limit reached. Resets at 5pm."})
    runner = FakeRunner([CompletedRun(1, out, "")])
    with pytest.raises(UsageLimitError):
        backend(tmp_path, runner).extract_page(PageRequest("GM 1", 2, png, "", "haiku"))
    assert read_ledger(tmp_path / "ledger.csv")[0]["error"].startswith("usage_limit")


def test_choose_model() -> None:
    assert choose_model(0.9, "haiku", "sonnet") == "haiku"
    assert choose_model(0.5, "haiku", "sonnet") == "sonnet"
    assert choose_model(None, "haiku", "sonnet") == "sonnet"


# --- stage ------------------------------------------------------------------------------


def _db(tmp_path: Path, png: Path, n_pages: int) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(str(tmp_path / "t.duckdb"))
    con.execute(SCHEMA)
    for p in range(1, n_pages + 1):
        con.execute(
            "insert into pages values "
            "(?, ?, 612, 792, 200, ?, ?, 'text', 'pdf_text_layer', 10, 0.9)",
            ["GM 08416-B", p, str(png), f"sha{p}"],
        )
    return con


class FakeBackend:
    name = "fake"

    def __init__(self, fail_at: int | None = None, bad_at: int | None = None) -> None:
        self.calls = 0
        self.fail_at, self.bad_at = fail_at, bad_at

    def extract_page(self, req: PageRequest) -> Any:
        from carotte.extract.claude_cli import PageResponse

        self.calls += 1
        if self.calls == self.fail_at:
            raise UsageLimitError("limit reached")
        structured = {"page_kind": "nonsense"} if self.calls == self.bad_at else PAGE
        return PageResponse(structured, req.model, 0.1)


def test_budget_cap_and_resume(tmp_path: Path, png: Path) -> None:
    con = _db(tmp_path, png, 5)
    b = FakeBackend()
    s = run_extract(
        con, b, tmp_path / "cache", max_calls=2, fast_model="haiku", strong_model="sonnet"
    )
    assert b.calls == 2 and s.ok == 2
    assert s.stopped == "budget" and s.resume_at == ("GM 08416-B", 3)
    # second run continues where the first stopped; done pages are not re-sent
    s2 = run_extract(
        con, b, tmp_path / "cache", max_calls=10, fast_model="haiku", strong_model="sonnet"
    )
    assert s2.skipped_done == 2 and s2.ok == 3 and s2.stopped == "completed"


def test_cache_prevents_paying_twice(tmp_path: Path, png: Path) -> None:
    con = _db(tmp_path, png, 2)
    run_extract(con, FakeBackend(), tmp_path / "cache", 10, "haiku", "sonnet")
    con.execute("delete from extractions")  # e.g. a fresh database, same cache folder
    b = FakeBackend()
    s = run_extract(con, b, tmp_path / "cache", 10, "haiku", "sonnet")
    assert b.calls == 0 and s.cached == 2
    assert (tmp_path / "cache" / f"{cache_key('sha1', 'haiku')}.json").exists()


def test_usage_limit_stops_cleanly(tmp_path: Path, png: Path) -> None:
    con = _db(tmp_path, png, 4)
    s = run_extract(con, FakeBackend(fail_at=2), tmp_path / "cache", 10, "haiku", "sonnet")
    assert s.stopped == "usage_limit" and s.resume_at == ("GM 08416-B", 2) and s.ok == 1


def test_invalid_output_is_kept_and_run_continues(tmp_path: Path, png: Path) -> None:
    con = _db(tmp_path, png, 3)
    s = run_extract(con, FakeBackend(bad_at=2), tmp_path / "cache", 10, "haiku", "sonnet")
    assert s.ok == 2 and s.invalid == 1
    status = con.execute("select status, payload from extractions where page = 2").fetchone()
    assert status is not None and status[0] == "invalid" and "nonsense" in status[1]
    PageExtraction.model_validate_json(
        con.execute("select payload from extractions where page = 1").fetchone()[0]  # type: ignore[index]
    )
