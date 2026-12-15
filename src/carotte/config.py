"""Runtime settings, read from environment and `.env`.

One rule is enforced here rather than documented: `ANTHROPIC_API_KEY` must not
be set. If it were, Claude Code would bill the paid API instead of the Pro plan.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

from carotte import __version__

Backend = Literal["claude_cli", "ollama", "anthropic_api"]


class ForbiddenApiKeyError(RuntimeError):
    """Raised when ANTHROPIC_API_KEY is present in the environment."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    contact_email: str = ""
    extractor_backend: Backend = "claude_cli"
    claude_bin: str = "claude"
    claude_model_fast: str = "haiku"
    claude_model_strong: str = "sonnet"
    max_claude_calls_per_run: int = 20
    # Work dir for `claude -p`. Must be outside the project so CLAUDE.md is not loaded.
    claude_workdir: Path = Path.home() / ".cache" / "carotte" / "claude-work"
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b-instruct-2507-q4_K_M"  # text: triage, translation
    ollama_vision_model: str = (
        "qwen3-vl:4b-instruct"  # page extraction when EXTRACTOR_BACKEND=ollama (no thinking mode)
    )
    ollama_embed_model: str = "snowflake-arctic-embed2"  # multilingual embeddings for Q&A
    qa_backend: Literal["ollama", "claude_cli"] = "ollama"  # answers and text-to-SQL
    # Measured on eval/qa_testset.json over 28 reports: BM25 alone beat BM25 + embeddings
    # (hit@3 83 % vs 61 %), so hybrid is opt-in (ADR-025).
    qa_retrieval: Literal["bm25", "hybrid"] = "bm25"
    http_min_interval_s: float = 2.0
    data_dir: Path = Path("data")

    @property
    def user_agent(self) -> str:
        base = (
            f"Carotte/{__version__} (independent research project; "
            "extracts drill-hole tables from public SIGEOM/EXAMINE reports"
        )
        if self.contact_email.strip():
            return f"{base}; contact: {self.contact_email.strip()})"
        return f"{base})"


def assert_no_api_key(environ: dict[str, str] | None = None) -> None:
    env = os.environ if environ is None else environ
    if env.get("ANTHROPIC_API_KEY"):
        raise ForbiddenApiKeyError(
            "ANTHROPIC_API_KEY is set. Carotte must run on the Claude Pro login via `claude -p`, "
            "never on paid API billing. Unset it (and remove it from .env / shell profile)."
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    assert_no_api_key()
    return Settings()
