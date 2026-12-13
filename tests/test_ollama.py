"""`ollama` backend with the Ollama HTTP API faked."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pymupdf
import pytest

from carotte.extract.base import BackendError, BackendUnavailableError, PageRequest
from carotte.extract.ollama import OllamaBackend
from carotte.extract.prompt import SYSTEM_PROMPT_IMAGE_ATTACHED
from carotte.ledger import read as read_ledger
from carotte.pdf import png_for_model
from carotte.schemas.extraction import page_extraction_json_schema
from tests.test_extract import PAGE


@pytest.fixture
def png(tmp_path: Path) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1700, 2200), False)
    pix.set_rect(pix.irect, (255, 255, 255))
    p = tmp_path / "p0013.png"
    pix.save(str(p))
    return p


def _backend(tmp_path: Path, handler: httpx.MockTransport) -> OllamaBackend:
    return OllamaBackend("http://ollama.test", "qwen3-vl:4b", tmp_path / "ledger.csv", transport=handler)


def test_request_and_response(tmp_path: Path, png: Path) -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.update(json.loads(req.content))
        out = {"message": {"content": json.dumps(PAGE)}, "prompt_eval_count": 2100, "eval_count": 900}
        return httpx.Response(200, json=out)

    resp = _backend(tmp_path, httpx.MockTransport(handler)).extract_page(
        PageRequest("GM 1", 13, png, "ocr text", "qwen3-vl:4b")
    )
    assert resp.structured == PAGE
    assert seen["format"] == page_extraction_json_schema()
    msgs = seen["messages"]
    assert isinstance(msgs, list) and msgs[0]["content"] == SYSTEM_PROMPT_IMAGE_ATTACHED
    assert len(msgs[1]["images"]) == 1 and "ocr text" in msgs[1]["content"]
    assert seen["options"] == {"temperature": 0, "num_ctx": 16384}
    row = read_ledger(tmp_path / "ledger.csv")[0]
    assert row["backend"] == "ollama" and row["input_tokens"] == "2100" and row["output_tokens"] == "900"


def test_unreachable_server_stops_the_run(tmp_path: Path, png: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(BackendUnavailableError):
        _backend(tmp_path, httpx.MockTransport(handler)).extract_page(PageRequest("GM 1", 1, png, "", ""))


def test_bad_json_is_a_recorded_error(tmp_path: Path, png: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"message": {"content": "{not json"}})

    with pytest.raises(BackendError):
        _backend(tmp_path, httpx.MockTransport(handler)).extract_page(PageRequest("GM 1", 1, png, "", ""))
    assert read_ledger(tmp_path / "ledger.csv")[0]["ok"] == "False"


def test_image_is_downscaled(png: Path) -> None:
    data = png_for_model(png, 1400)
    pix = pymupdf.Pixmap(data)
    assert max(pix.width, pix.height) <= 1400
    assert abs(pix.width / pix.height - 1700 / 2200) < 0.01
    assert base64.b64encode(data)
