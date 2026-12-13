"""`claude_cli` backend: one page per `claude -p` call, on the operator's Pro login.

Flags (checked against code.claude.com/docs/en/headless and cli-reference, 2026-12-13):
  -p PROMPT --output-format json --json-schema '<inline schema>' --model <alias>
  --system-prompt <ours>     replaces the large default prompt (fewer tokens per call)
  --tools Read               the only tool that exists in the session
  --allowedTools Read        and it is pre-approved (print mode denies unapproved calls)
  --max-turns N              hard stop on agent loops
  --no-session-persistence   nothing saved to ~/.claude
  --strict-mcp-config        no MCP servers
Never `--bare`: it requires ANTHROPIC_API_KEY, i.e. paid API billing.

The subprocess runs in a work directory OUTSIDE the project, so the project's CLAUDE.md
is not loaded into every call. The page PNG is copied there and read as ./<name>.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from carotte.extract.prompt import SYSTEM_PROMPT, build_user_prompt
from carotte.ledger import LedgerRow
from carotte.ledger import append as ledger_append
from carotte.schemas.extraction import page_extraction_json_schema

_USAGE_LIMIT = re.compile(
    r"usage limit|rate limit|limit reached|limit will reset|resets at|out of (extra )?usage|"
    r"5-hour limit|weekly limit|too many requests|overloaded_error|\b429\b",
    re.I,
)
FORBIDDEN_FLAGS = frozenset({"--bare", "--dangerously-skip-permissions"})


class BackendError(RuntimeError):
    """The call ran but produced no usable structured output."""


class UsageLimitError(RuntimeError):
    """Pro usage (or a rate limit) is exhausted. Stop the run cleanly and resume later."""


@dataclass(frozen=True)
class CompletedRun:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[[Sequence[str], Path, Mapping[str, str], float], CompletedRun]


def subprocess_runner(
    argv: Sequence[str], cwd: Path, env: Mapping[str, str], timeout: float
) -> CompletedRun:
    p = subprocess.run(  # argv is a list built by us; no shell
        list(argv),
        cwd=cwd,
        env=dict(env),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    return CompletedRun(p.returncode, p.stdout, p.stderr)


_PARENT_SESSION_PREFIXES = (
    "CLAUDE_CODE_",
    "CLAUDE_AGENT_SDK_",
    "CLAUDE_DESKTOP_",
    "CLAUDE_PREVIEW_",
)
_PARENT_SESSION_VARS = frozenset({"CLAUDECODE", "CLAUDE_PID", "CLAUDE_EFFORT"})
# Legitimate user settings that look like session variables but must be passed through.
_KEEP = frozenset({"CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR"})


def child_env(environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Environment for the child `claude -p`.

    - Never carries ANTHROPIC_API_KEY (paid billing).
    - Drops variables a parent Claude Code session sets (e.g. when the pipeline is
      launched from inside a coding session). They would change how the child runs and
      authenticates: CLAUDE_CODE_SIMPLE, for one, is what `--bare` sets.
    """
    src = dict(os.environ if environ is None else environ)
    env = {
        k: v
        for k, v in src.items()
        if k in _KEEP or not (k in _PARENT_SESSION_VARS or k.startswith(_PARENT_SESSION_PREFIXES))
    }
    env.pop("ANTHROPIC_API_KEY", None)
    return env


@dataclass
class PageRequest:
    doc_id: str
    page: int
    png_path: Path
    ocr_text: str
    model: str


@dataclass
class PageResponse:
    structured: dict[str, Any]
    model: str
    duration_s: float
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class ClaudeCliBackend:
    claude_bin: str
    workdir: Path
    ledger_path: Path
    max_turns: int = 6
    timeout_s: float = 600.0
    runner: Runner = subprocess_runner
    name: str = "claude_cli"

    def build_argv(self, prompt: str, model: str) -> list[str]:
        schema = json.dumps(page_extraction_json_schema(), separators=(",", ":"))
        argv = [
            self.claude_bin, "-p", prompt,
            "--output-format", "json",
            "--json-schema", schema,
            "--model", model,
            "--system-prompt", SYSTEM_PROMPT,
            "--tools", "Read",
            "--allowedTools", "Read",
            "--max-turns", str(self.max_turns),
            "--no-session-persistence",
            "--strict-mcp-config",
        ]  # fmt: skip
        if FORBIDDEN_FLAGS.intersection(argv):
            raise RuntimeError(f"forbidden flag in argv: {FORBIDDEN_FLAGS.intersection(argv)}")
        return argv

    def extract_page(self, req: PageRequest) -> PageResponse:
        self.workdir.mkdir(parents=True, exist_ok=True)
        image_name = f"page_{req.page:04d}.png"
        shutil.copyfile(req.png_path, self.workdir / image_name)
        prompt = build_user_prompt(req.doc_id, req.page, image_name, req.ocr_text)
        argv = self.build_argv(prompt, req.model)

        t0 = time.monotonic()
        try:
            run = self.runner(argv, self.workdir, child_env(), self.timeout_s)
        except subprocess.TimeoutExpired as exc:
            self._log(req, time.monotonic() - t0, {}, ok=False, error=f"timeout: {exc}")
            raise BackendError(f"timeout after {self.timeout_s}s") from exc
        finally:
            (self.workdir / image_name).unlink(missing_ok=True)
        duration = time.monotonic() - t0

        data: dict[str, Any] = {}
        try:
            parsed = json.loads(run.stdout) if run.stdout.strip() else {}
            data = parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            data = {}
        text_blob = f"{run.stderr}\n{data.get('result', '') if data else run.stdout}"

        failed = run.returncode != 0 or bool(data.get("is_error"))
        if failed and _USAGE_LIMIT.search(text_blob):
            self._log(req, duration, data, ok=False, error="usage_limit: " + _short(text_blob))
            raise UsageLimitError(_short(text_blob))
        structured = data.get("structured_output")
        if failed or not isinstance(structured, dict):
            reason = data.get("subtype") or f"exit {run.returncode}"
            self._log(req, duration, data, ok=False, error=f"{reason}: {_short(text_blob)}")
            raise BackendError(f"no structured output ({reason})")
        self._log(req, duration, data, ok=True)
        return PageResponse(structured, req.model, duration, dict(data.get("usage") or {}))

    def _log(
        self, req: PageRequest, duration: float, data: Mapping[str, Any], ok: bool, error: str = ""
    ) -> None:
        usage = data.get("usage") or {}
        ledger_append(
            LedgerRow(
                backend=self.name,
                model=req.model,
                doc_id=req.doc_id,
                page=req.page,
                purpose="extract_page",
                duration_s=round(duration, 2),
                ok=ok,
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                cache_read_tokens=usage.get("cache_read_input_tokens"),
                cache_creation_tokens=usage.get("cache_creation_input_tokens"),
                num_turns=data.get("num_turns"),
                total_cost_usd_reported=data.get("total_cost_usd"),
                error=error,
            ),
            self.ledger_path,
        )


def _short(text: str, n: int = 300) -> str:
    return re.sub(r"\s+", " ", text).strip()[:n]
