"""`anthropic_api` backend: STUB. Shows how a company would run the same pipeline on its own
Anthropic API account. It is never called in this project (rule 6: no paid API) and the
CLI refuses EXTRACTOR_BACKEND=anthropic_api.

The contract is the same as the other backends: same system prompt, same JSON Schema
(sent as a tool the model must call), same ledger, same validation downstream. A client
object is injected, so tests use a fake and no network or key is ever involved.
"""

from __future__ import annotations

import base64
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from carotte.extract.base import BackendError, PageRequest, PageResponse, UsageLimitError
from carotte.extract.prompt import SYSTEM_PROMPT_IMAGE_ATTACHED, build_user_prompt
from carotte.ledger import LedgerRow
from carotte.ledger import append as ledger_append
from carotte.pdf import png_for_model
from carotte.schemas.extraction import page_extraction_json_schema

TOOL_NAME = "record_page_extraction"


class MessagesClient(Protocol):
    """The subset of `anthropic.Anthropic().messages` this backend needs."""

    def create(self, **kwargs: Any) -> Any: ...


@dataclass
class AnthropicApiBackend:
    messages: MessagesClient
    ledger_path: Path
    max_tokens: int = 16000
    max_side: int = 1568
    name: str = "anthropic_api"

    def request_body(self, req: PageRequest) -> dict[str, Any]:
        image = base64.b64encode(png_for_model(req.png_path, self.max_side)).decode()
        text = build_user_prompt(req.doc_id, req.page, req.png_path.name, req.ocr_text)
        source = {"type": "base64", "media_type": "image/png", "data": image}
        return {
            "model": req.model,
            "max_tokens": self.max_tokens,
            "system": SYSTEM_PROMPT_IMAGE_ATTACHED,
            "tools": [
                {
                    "name": TOOL_NAME,
                    "description": "Record the transcription of this page.",
                    "input_schema": page_extraction_json_schema(),
                }
            ],
            "tool_choice": {"type": "tool", "name": TOOL_NAME},
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": source},
                        {"type": "text", "text": text},
                    ],
                }
            ],
        }  # fmt: skip

    def extract_page(self, req: PageRequest) -> PageResponse:
        t0 = time.monotonic()
        try:
            msg = self.messages.create(**self.request_body(req))
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            self._log(req, time.monotonic() - t0, None, ok=False, error=f"{type(exc).__name__}: {exc}")
            if status in (429, 529):
                raise UsageLimitError(str(exc)) from exc
            raise BackendError(str(exc)) from exc
        duration = time.monotonic() - t0
        blocks = [b for b in getattr(msg, "content", []) if getattr(b, "type", "") == "tool_use"]
        if not blocks or not isinstance(blocks[0].input, dict):
            self._log(req, duration, msg, ok=False, error="no tool_use block")
            raise BackendError("model did not return the extraction tool call")
        self._log(req, duration, msg, ok=True)
        usage = getattr(msg, "usage", None)
        return PageResponse(
            dict(blocks[0].input), req.model, duration,
            {"input_tokens": getattr(usage, "input_tokens", None),
             "output_tokens": getattr(usage, "output_tokens", None)},
        )  # fmt: skip

    def _log(self, req: PageRequest, duration: float, msg: Any, ok: bool, error: str = "") -> None:
        usage = getattr(msg, "usage", None)
        ledger_append(
            LedgerRow(
                backend=self.name, model=req.model, doc_id=req.doc_id, page=req.page,
                purpose="extract_page", duration_s=round(duration, 2), ok=ok,
                input_tokens=getattr(usage, "input_tokens", None),
                output_tokens=getattr(usage, "output_tokens", None),
                cache_read_tokens=getattr(usage, "cache_read_input_tokens", None),
                cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", None),
                num_turns=1, error=error,
            ),
            self.ledger_path,
        )  # fmt: skip
