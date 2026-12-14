"""One small interface for Q&A model calls: local Ollama (default) or `claude -p` (Pro login).

Both return a JSON object validated against a schema. Every call goes in the usage ledger
(purpose qa_answer or qa_sql). Nothing here ever uses an API key.
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from carotte.extract.claude_cli import Runner, child_env, subprocess_runner
from carotte.ledger import LedgerRow
from carotte.ledger import append as ledger_append


class LlmError(RuntimeError):
    pass


@dataclass
class OllamaLlm:
    host: str
    model: str
    ledger_path: Path
    transport: httpx.BaseTransport | None = None
    timeout_s: float = 300.0
    name: str = "ollama"

    def json(self, system: str, user: str, schema: dict[str, Any], purpose: str) -> dict[str, Any]:
        body = {
            "model": self.model, "stream": False, "format": schema,
            "options": {"temperature": 0, "num_ctx": 16384},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }  # fmt: skip
        t0 = time.monotonic()
        data: dict[str, Any] = {}
        ok, err = False, ""
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as c:
                r = c.post(f"{self.host.rstrip('/')}/api/chat", json=body)
            data = r.json() if r.content else {}
            if r.status_code != 200:
                err = f"HTTP {r.status_code}: {data.get('error')}"
                raise LlmError(err)
            out = json.loads((data.get("message") or {}).get("content", ""))
            if not isinstance(out, dict):
                err = "not a JSON object"
                raise LlmError(err)
            ok = True
            return out
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            err = err or f"{type(exc).__name__}: {exc}"
            raise LlmError(err) from exc
        finally:
            ledger_append(
                LedgerRow(backend=self.name, model=self.model, doc_id="", page=None, purpose=purpose,
                          duration_s=round(time.monotonic() - t0, 2), ok=ok,
                          input_tokens=data.get("prompt_eval_count"), output_tokens=data.get("eval_count"),
                          num_turns=1, error=err),
                self.ledger_path,
            )  # fmt: skip


@dataclass
class ClaudeCliLlm:
    claude_bin: str
    model: str
    workdir: Path
    ledger_path: Path
    runner: Runner = field(default=subprocess_runner)
    name: str = "claude_cli"

    def json(self, system: str, user: str, schema: dict[str, Any], purpose: str) -> dict[str, Any]:
        if shutil.which(self.claude_bin) is None and self.runner is subprocess_runner:
            raise LlmError(f"Claude Code CLI not found ({self.claude_bin})")
        self.workdir.mkdir(parents=True, exist_ok=True)
        argv = [
            self.claude_bin, "-p", user, "--output-format", "json",
            "--json-schema", json.dumps(schema, separators=(",", ":")), "--model", self.model,
            "--system-prompt", system, "--tools", "", "--max-turns", "3",
            "--no-session-persistence", "--strict-mcp-config",
        ]  # fmt: skip
        t0 = time.monotonic()
        run = self.runner(argv, self.workdir, child_env(), 300.0)
        try:
            data = json.loads(run.stdout) if run.stdout.strip() else {}
        except json.JSONDecodeError:
            data = {}
        out = data.get("structured_output")
        ok = run.returncode == 0 and isinstance(out, dict)
        usage = data.get("usage") or {}
        ledger_append(
            LedgerRow(backend=self.name, model=self.model, doc_id="", page=None, purpose=purpose,
                      duration_s=round(time.monotonic() - t0, 2), ok=ok,
                      input_tokens=usage.get("input_tokens"), output_tokens=usage.get("output_tokens"),
                      cache_read_tokens=usage.get("cache_read_input_tokens"),
                      cache_creation_tokens=usage.get("cache_creation_input_tokens"),
                      num_turns=data.get("num_turns"), total_cost_usd_reported=data.get("total_cost_usd"),
                      error="" if ok else (str(data.get("result", ""))[:300] or f"exit {run.returncode}")),
            self.ledger_path,
        )  # fmt: skip
        if not ok or not isinstance(out, dict):
            raise LlmError("claude -p returned no structured output")
        return dict(out)
