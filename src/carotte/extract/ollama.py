"""`ollama` backend: fully local page extraction with a vision model (no key, no internet).

Same contract as `claude_cli`: same rules (prompt), same JSON Schema (passed as Ollama's
`format`, which constrains decoding to the schema), same ledger. Results are labelled with
backend and model everywhere, and measured separately (never mixed into Claude metrics).

The page image is downscaled so its long side is at most `max_side` pixels: a 6 GB GPU
cannot hold a full 200 dpi page in a 4B vision model's context.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from carotte.extract.base import BackendError, BackendUnavailableError, PageRequest, PageResponse
from carotte.extract.prompt import SYSTEM_PROMPT_IMAGE_ATTACHED, build_user_prompt
from carotte.ledger import LedgerRow
from carotte.ledger import append as ledger_append
from carotte.pdf import png_for_model
from carotte.schemas.extraction import page_extraction_json_schema


@dataclass
class OllamaBackend:
    host: str
    model: str
    ledger_path: Path
    max_side: int = 1400
    num_ctx: int = 16384
    timeout_s: float = 900.0
    transport: httpx.BaseTransport | None = None
    name: str = "ollama"

    def extract_page(self, req: PageRequest) -> PageResponse:
        image = base64.b64encode(png_for_model(req.png_path, self.max_side)).decode()
        prompt = build_user_prompt(req.doc_id, req.page, req.png_path.name, req.ocr_text)
        body = {
            "model": req.model or self.model,
            "stream": False,
            # Qwen3-VL reasons before answering by default; on a page that uses the whole context
            # and leaves the answer empty. Transcription needs no reasoning.
            "think": False,
            "format": page_extraction_json_schema(),
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT_IMAGE_ATTACHED},
                {"role": "user", "content": prompt, "images": [image]},
            ],
        }
        t0 = time.monotonic()
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as c:
                r = c.post(f"{self.host.rstrip('/')}/api/chat", json=body)
        except httpx.ConnectError as exc:
            raise BackendUnavailableError(
                f"Ollama is not reachable at {self.host}. Start it (`ollama serve`) and pull "
                f"the model (`ollama pull {req.model or self.model}`)."
            ) from exc
        except httpx.HTTPError as exc:
            self._log(req, time.monotonic() - t0, {}, ok=False, error=str(exc))
            raise BackendError(f"ollama request failed: {exc}") from exc
        duration = time.monotonic() - t0
        if r.status_code == 404:
            raise BackendUnavailableError(f"model {req.model or self.model!r} is not pulled in Ollama")
        data: dict[str, Any] = r.json() if r.content else {}
        if r.status_code != 200:
            self._log(req, duration, data, ok=False, error=f"HTTP {r.status_code}: {data.get('error')}")
            raise BackendError(f"ollama HTTP {r.status_code}: {data.get('error')}")
        content = (data.get("message") or {}).get("content", "")
        try:
            structured = json.loads(content)
        except json.JSONDecodeError as exc:
            self._log(req, duration, data, ok=False, error=f"invalid JSON: {content[:200]}")
            raise BackendError("model output is not valid JSON") from exc
        if not isinstance(structured, dict):
            self._log(req, duration, data, ok=False, error="JSON is not an object")
            raise BackendError("model output is not a JSON object")
        self._log(req, duration, data, ok=True)
        usage = {"input_tokens": data.get("prompt_eval_count"), "output_tokens": data.get("eval_count")}
        return PageResponse(structured, req.model or self.model, duration, usage)

    def _log(
        self, req: PageRequest, duration: float, data: dict[str, Any], ok: bool, error: str = ""
    ) -> None:
        ledger_append(
            LedgerRow(
                backend=self.name,
                model=req.model or self.model,
                doc_id=req.doc_id,
                page=req.page,
                purpose="extract_page",
                duration_s=round(duration, 2),
                ok=ok,
                input_tokens=data.get("prompt_eval_count"),
                output_tokens=data.get("eval_count"),
                num_turns=1,
                error=error,
            ),
            self.ledger_path,
        )
