from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from carotte.http import HardStopError, PoliteClient


def _client(tmp_path: Path, handler: httpx.MockTransport, sleeps: list[float]) -> PoliteClient:
    return PoliteClient(
        "test-agent",
        tmp_path / "cache",
        min_interval=0.0,
        backoff_base=1.0,
        sleep=sleeps.append,
        transport=handler,
    )


def test_retries_with_exponential_backoff(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(503)
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    sleeps: list[float] = []
    with _client(tmp_path, httpx.MockTransport(handler), sleeps) as c:
        assert c.get_text("https://example.test/a") == "ok"
    assert calls["n"] == 3
    assert sleeps == [1.0, 2.0]


def test_honours_retry_after(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"retry-after": "7"})
        return httpx.Response(200, text="ok")

    sleeps: list[float] = []
    with _client(tmp_path, httpx.MockTransport(handler), sleeps) as c:
        c.get_text("https://example.test/b")
    assert sleeps == [7.0]


def test_cache_prevents_second_request(tmp_path: Path) -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text="body")

    with _client(tmp_path, httpx.MockTransport(handler), []) as c:
        c.get_text("https://example.test/c")
        c.get_text("https://example.test/c")
    assert calls["n"] == 1


def test_user_agent_is_sent(tmp_path: Path) -> None:
    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.headers["user-agent"])
        return httpx.Response(200, text="x")

    with _client(tmp_path, httpx.MockTransport(handler), []) as c:
        c.get_text("https://example.test/ua")
    assert seen == ["test-agent"]


def test_captcha_page_is_a_hard_stop(tmp_path: Path) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        html = "<html><div class='g-recaptcha'></div></html>"
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})

    with _client(tmp_path, httpx.MockTransport(handler), []) as c, pytest.raises(HardStopError):
        c.get_text("https://example.test/captcha")


def test_download_resumes_partial_file(tmp_path: Path) -> None:
    payload = b"0123456789" * 100
    ranges: list[str | None] = []

    def handler(req: httpx.Request) -> httpx.Response:
        rng = req.headers.get("range")
        ranges.append(rng)
        if rng:
            start = int(rng.removeprefix("bytes=").rstrip("-"))
            return httpx.Response(206, content=payload[start:])
        return httpx.Response(200, content=payload)

    dest = tmp_path / "out" / "file.bin"
    dest.parent.mkdir(parents=True)
    (dest.parent / "file.bin.part").write_bytes(payload[:300])
    with _client(tmp_path, httpx.MockTransport(handler), []) as c:
        res = c.download("https://example.test/file.bin", dest)
        again = c.download("https://example.test/file.bin", dest)
    assert ranges == ["bytes=300-"]
    assert dest.read_bytes() == payload
    assert res.bytes == len(payload) and not res.from_cache
    assert again.from_cache and again.sha256 == res.sha256


class _DroppingStream(httpx.SyncByteStream):
    """Yields part of the body, then fails like a server closing the socket."""

    def __init__(self, data: bytes) -> None:
        self.data = data

    def __iter__(self):  # type: ignore[no-untyped-def]
        yield self.data
        raise httpx.RemoteProtocolError("peer closed connection")


def test_download_resumes_after_connection_drop(tmp_path: Path) -> None:
    payload = bytes(range(256)) * 40
    ranges: list[str | None] = []

    def handler(req: httpx.Request) -> httpx.Response:
        rng = req.headers.get("range")
        ranges.append(rng)
        if rng is None:
            headers = {"content-length": str(len(payload))}
            return httpx.Response(200, headers=headers, stream=_DroppingStream(payload[:1000]))
        start = int(rng.removeprefix("bytes=").rstrip("-"))
        headers = {"content-range": f"bytes {start}-{len(payload) - 1}/{len(payload)}"}
        return httpx.Response(206, headers=headers, content=payload[start:])

    sleeps: list[float] = []
    dest = tmp_path / "big.zip"
    with _client(tmp_path, httpx.MockTransport(handler), sleeps) as c:
        res = c.download("https://example.test/big.zip", dest, chunk=100)
    assert ranges == [None, "bytes=1000-"]
    assert sleeps == [1.0]
    assert dest.read_bytes() == payload and res.bytes == len(payload)
