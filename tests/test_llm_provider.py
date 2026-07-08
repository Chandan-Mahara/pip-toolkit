from narrative import llm_provider


def _clear_llm_env(monkeypatch):
    for key in (
        "LLM_PROVIDER",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "ALLOW_OPENAI_LLM",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_MODEL",
    ):
        monkeypatch.delenv(key, raising=False)


def test_auto_does_not_select_openai_when_only_openai_key_present(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)

    cfg = llm_provider.resolve_provider()

    assert cfg.provider == "none"
    assert cfg.model is None
    assert "auto: no API key" in cfg.reason


def test_auto_selects_claude_even_when_openai_key_is_present(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)

    cfg = llm_provider.resolve_provider()

    assert cfg.provider == "claude"
    assert cfg.model == llm_provider.DEFAULT_CLAUDE_MODEL
    assert cfg.available is True
    assert cfg.reason == "auto: ANTHROPIC_API_KEY present"


def test_explicit_openai_requires_opt_in_flag(monkeypatch):
    _clear_llm_env(monkeypatch)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)

    blocked = llm_provider.resolve_provider()

    assert blocked.provider == "none"
    assert "ALLOW_OPENAI_LLM=true is required" in blocked.reason

    monkeypatch.setenv("ALLOW_OPENAI_LLM", "true")
    allowed = llm_provider.resolve_provider()

    assert allowed.provider == "openai"
    assert allowed.model == llm_provider.DEFAULT_OPENAI_MODEL
    assert allowed.available is True
