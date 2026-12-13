"""A polite HTTP client for government servers.

- At most one request every `min_interval` seconds (default 2 s), across the process.
- Retries on 429 / 5xx / network errors with exponential backoff, honouring Retry-After.
- Descriptive User-Agent (includes CONTACT_EMAIL when set).
- Responses cached on disk; a cached URL is never fetched twice.
- Downloads are resumable (HTTP Range on a `.part` file).
- Login pages, CAPTCHAs and terms walls raise `HardStopError`: a human must decide.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from carotte.log import get_logger

log = get_logger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}
_HARD_STOP_PATTERNS = re.compile(
    r"captcha|recaptcha|hcaptcha|cf-challenge|"
    r"<input[^>]+type=[\"']?password|"
    r"accept(?:ez)?\s+(?:the\s+|les\s+)?(?:terms|conditions)",
    re.IGNORECASE,
)


class HardStopError(RuntimeError):
    """The source wants a login, a CAPTCHA or terms acceptance. Stop and ask a human."""


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    url: str
    sha256: str
    bytes: int
    from_cache: bool
    content_type: str | None


class _RateLimiter:
    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._last = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            delay = self._last + self.min_interval - now
            if delay > 0:
                time.sleep(delay)
            self._last = time.monotonic()


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def _looks_like_hard_stop(resp: httpx.Response) -> bool:
    if resp.status_code in (401, 407):
        return True
    ctype = resp.headers.get("content-type", "")
    if "html" not in ctype:
        return False
    head = resp.text[:20000]
    return bool(_HARD_STOP_PATTERNS.search(head))


class PoliteClient:
    def __init__(
        self,
        user_agent: str,
        cache_dir: Path,
        min_interval: float = 2.0,
        max_retries: int = 5,
        backoff_base: float = 2.0,
        timeout: float = 120.0,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self._sleep = sleep
        self._limiter = _RateLimiter(min_interval)
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.8"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    # -- low level -------------------------------------------------------------------------

    def _request(
        self, method: str, url: str, headers: dict[str, str] | None = None, stream: bool = False
    ) -> httpx.Response:
        attempt = 0
        while True:
            self._limiter.wait()
            try:
                req = self._client.build_request(method, url, headers=headers)
                resp = self._client.send(req, stream=stream)
            except httpx.TransportError as exc:
                if attempt >= self.max_retries:
                    raise
                delay = self.backoff_base * (2**attempt)
                log.warning("http.retry", url=url, error=str(exc), delay_s=delay)
                self._sleep(delay)
                attempt += 1
                continue
            if resp.status_code in RETRY_STATUS and attempt < self.max_retries:
                retry_after = resp.headers.get("retry-after", "")
                delay = (
                    float(retry_after)
                    if retry_after.isdigit()
                    else self.backoff_base * (2**attempt)
                )
                log.warning("http.retry", url=url, status=resp.status_code, delay_s=delay)
                resp.close()
                self._sleep(delay)
                attempt += 1
                continue
            return resp

    # -- cached GET ------------------------------------------------------------------------

    def _cache_path(self, url: str) -> Path:
        key = hashlib.sha256(url.encode()).hexdigest()[:32]
        return self.cache_dir / f"{key}.body"

    def get_text(self, url: str, use_cache: bool = True) -> str:
        """GET a small text resource (HTML, JSON, CSV header). Cached on disk by URL."""
        path = self._cache_path(url)
        meta = path.with_suffix(".json")
        if use_cache and path.exists():
            return path.read_text(encoding="utf-8")
        resp = self._request("GET", url)
        if _looks_like_hard_stop(resp):
            raise HardStopError(f"{url} looks like a login/CAPTCHA/terms page. Ask the operator.")
        resp.raise_for_status()
        text = resp.text
        path.write_text(text, encoding="utf-8")
        meta.write_text(
            json.dumps(
                {
                    "url": url,
                    "final_url": str(resp.url),
                    "status": resp.status_code,
                    "content_type": resp.headers.get("content-type"),
                    "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }
            ),
            encoding="utf-8",
        )
        return text

    def get_json(self, url: str, use_cache: bool = True) -> object:
        return json.loads(self.get_text(url, use_cache=use_cache))

    def head(self, url: str) -> httpx.Response:
        return self._request("HEAD", url)

    # -- resumable download ----------------------------------------------------------------

    def download(self, url: str, dest: Path, chunk: int = 1 << 16) -> DownloadResult:
        """Download `url` to `dest`. Skips if `dest` exists; resumes a partial `.part` file.

        A connection dropped mid-body is retried with backoff, resuming from the bytes
        already on disk. The final size is checked against the server's announced length.
        """
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            return DownloadResult(dest, url, sha256_file(dest), dest.stat().st_size, True, None)

        part = dest.with_name(dest.name + ".part")
        attempt = 0
        while True:
            try:
                expected, content_type = self._download_once(url, part, chunk)
                break
            except (httpx.TransportError, _IncompleteBodyError) as exc:
                if attempt >= self.max_retries:
                    raise
                delay = self.backoff_base * (2**attempt)
                have = part.stat().st_size if part.exists() else 0
                log.warning("http.resume", url=url, error=str(exc), have=have, delay_s=delay)
                self._sleep(delay)
                attempt += 1
        size = part.stat().st_size
        if expected is not None and size != expected:
            raise _IncompleteBodyError(f"{url}: got {size} bytes, expected {expected}")
        part.rename(dest)
        log.info("http.downloaded", url=url, dest=str(dest), bytes=size)
        return DownloadResult(dest, url, sha256_file(dest), size, False, content_type)

    def _download_once(self, url: str, part: Path, chunk: int) -> tuple[int | None, str | None]:
        """One GET (with Range if resuming). Returns (expected total size, content type)."""
        have = part.stat().st_size if part.exists() else 0
        # identity: Range offsets must refer to the bytes we write, not a gzip stream
        headers = {"Accept-Encoding": "identity"}
        if have:
            headers["Range"] = f"bytes={have}-"
        resp = self._request("GET", url, headers=headers, stream=True)
        try:
            content_type = resp.headers.get("content-type")
            if resp.status_code == 416 and have:  # .part is already complete
                return None, content_type
            if "html" in (content_type or ""):
                resp.read()
                if _looks_like_hard_stop(resp):
                    raise HardStopError(f"{url} returned a login/CAPTCHA/terms page.")
            resp.raise_for_status()
            expected = _expected_total(resp, have)
            mode = "ab" if resp.status_code == 206 else "wb"
            with part.open(mode) as f:
                for block in resp.iter_bytes(chunk):
                    f.write(block)
            got = part.stat().st_size
            if expected is not None and got < expected:
                raise _IncompleteBodyError(f"{url}: {got}/{expected} bytes")
            return expected, content_type
        finally:
            resp.close()


class _IncompleteBodyError(RuntimeError):
    pass


def _expected_total(resp: httpx.Response, have: int) -> int | None:
    if resp.status_code == 206:
        total = resp.headers.get("content-range", "").rpartition("/")[2]
        return int(total) if total.isdigit() else None
    length = resp.headers.get("content-length", "")
    return int(length) if length.isdigit() else None
