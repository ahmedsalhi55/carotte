"""anthropic_api stub: exercised with a fake client only. No network, no key."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from carotte.extract.anthropic_api import TOOL_NAME, AnthropicApiBackend
from carotte.extract.base import BackendError, PageRequest, UsageLimitError
from carotte.ledger import read as read_ledger
from tests.test_extract import PAGE
from tests.test_ollama import png  # noqa: F401  (fixture)


@dataclass
class Block:
    type: str
    input: Any = None


@dataclass
class Usage:
    input_tokens: int = 3000
    output_tokens: int = 800


@dataclass
class Msg:
    content: list[Block]
    usage: Usage = field(default_factory=Usage)


class FakeMessages:
    def __init__(self, result: Any) -> None:
        self.result = result
        self.kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_tool_call_is_forced_and_parsed(tmp_path: Path, png: Path) -> None:  # noqa: F811
    fake = FakeMessages(Msg([Block("tool_use", PAGE)]))
    b = AnthropicApiBackend(fake, tmp_path / "l.csv")
    resp = b.extract_page(PageRequest("GM 1", 1, png, "", "claude-sonnet-5-5"))
    assert resp.structured == PAGE and resp.usage["input_tokens"] == 3000
    assert fake.kwargs["tool_choice"] == {"type": "tool", "name": TOOL_NAME}
    assert fake.kwargs["messages"][0]["content"][0]["type"] == "image"
    assert read_ledger(tmp_path / "l.csv")[0]["backend"] == "anthropic_api"


def test_rate_limit_and_missing_tool(tmp_path: Path, png: Path) -> None:  # noqa: F811
    class RateLimitedError(Exception):
        status_code = 429

    with pytest.raises(UsageLimitError):
        AnthropicApiBackend(FakeMessages(RateLimitedError("slow down")), tmp_path / "l.csv").extract_page(
            PageRequest("GM 1", 1, png, "", "m")
        )
    with pytest.raises(BackendError):
        AnthropicApiBackend(FakeMessages(Msg([Block("text")])), tmp_path / "l.csv").extract_page(
            PageRequest("GM 1", 1, png, "", "m")
        )
