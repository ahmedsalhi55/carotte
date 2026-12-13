"""Types and errors shared by every extraction backend (claude_cli, ollama, anthropic_api)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class BackendError(RuntimeError):
    """The call ran but produced no usable structured output. Recorded; the run continues."""


class UsageLimitError(RuntimeError):
    """Usage or rate limit reached. Stop the run cleanly and resume later."""


class BackendUnavailableError(RuntimeError):
    """The backend cannot be reached at all (e.g. Ollama not running). Stop the run."""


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


class Backend(Protocol):
    name: str

    def extract_page(self, req: PageRequest) -> PageResponse: ...
