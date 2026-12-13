from __future__ import annotations

import pytest

from carotte.config import ForbiddenApiKeyError, Settings, assert_no_api_key


def test_api_key_is_refused() -> None:
    with pytest.raises(ForbiddenApiKeyError):
        assert_no_api_key({"ANTHROPIC_API_KEY": "sk-whatever"})


def test_no_api_key_is_fine() -> None:
    assert_no_api_key({"PATH": "/usr/bin"})


def test_user_agent_includes_contact_only_when_set() -> None:
    assert "contact:" not in Settings(contact_email="", _env_file=None).user_agent  # type: ignore[call-arg]
    ua = Settings(contact_email="ops@example.org", _env_file=None).user_agent  # type: ignore[call-arg]
    assert "contact: ops@example.org" in ua
