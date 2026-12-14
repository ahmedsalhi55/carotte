"""Factories used by the CLI and the API, from settings."""

from __future__ import annotations

from carotte.config import Settings
from carotte.qa.index import Embedder
from carotte.qa.llm import ClaudeCliLlm, OllamaLlm


def make_llm(s: Settings) -> OllamaLlm | ClaudeCliLlm:
    ledger = s.data_dir / "usage_ledger.csv"
    if s.qa_backend == "claude_cli":
        return ClaudeCliLlm(s.claude_bin, s.claude_model_fast, s.claude_workdir.expanduser(), ledger)
    return OllamaLlm(s.ollama_host, s.ollama_model, ledger)


def make_embedder(s: Settings) -> Embedder:
    return Embedder(s.ollama_host, s.ollama_embed_model)
