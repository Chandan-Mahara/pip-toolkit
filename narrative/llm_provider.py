"""
narrative/llm_provider.py - Claude-first LLM wrapper (text generation only).

Resolves an LLM backend from the environment and returns NARRATIVE TEXT ONLY.
The wrapper never computes, alters, or invents numbers — that is enforced by the
caller (report_generator) via a number-guard. This module just turns a
system+user prompt into prose, or returns None so the caller uses its
deterministic template fallback.

Supported providers:
  1. Claude   - ANTHROPIC_API_KEY   (default model: claude-sonnet-4-6, ANTHROPIC_MODEL)
  2. OpenAI   - explicit deviation only: LLM_PROVIDER=openai plus ALLOW_OPENAI_LLM=true

Override detection with LLM_PROVIDER = openai | claude | none | auto (default auto).

HARD RULES honoured here:
  - API keys come from environment variables only — never hardcoded.
  - No client data or PII is logged. We log provider/model/token-count only.
  - If no key/SDK is available, generate() returns None (caller falls back).

Compliance note: CLAUDE.md names Claude API (claude-sonnet-4-6) as the ONLY
approved provider. OpenAI is never auto-selected; enabling it requires the
explicit ALLOW_OPENAI_LLM=true opt-in and documented sign-off.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

logger = logging.getLogger("llm_provider")

DEFAULT_OPENAI_MODEL = "gpt-4o"
DEFAULT_CLAUDE_MODEL = "claude-sonnet-4-6"
OPENAI_OPT_IN_ENV = "ALLOW_OPENAI_LLM"


@dataclass
class ProviderConfig:
    provider: str          # "openai" | "claude" | "none"
    model: str | None
    available: bool
    reason: str            # human-readable resolution reason (no secrets)


def resolve_provider() -> ProviderConfig:
    """Decide which LLM backend to use, from env only. Never reads key values."""
    choice = os.environ.get("LLM_PROVIDER", "auto").strip().lower()

    has_claude_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    openai_opted_in = os.environ.get(OPENAI_OPT_IN_ENV, "").strip().lower() in {
        "1", "true", "yes", "y"
    }

    def _openai_cfg(reason: str) -> ProviderConfig:
        model = os.environ.get("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        return ProviderConfig("openai", model, _sdk_available("openai"), reason)

    def _claude_cfg(reason: str) -> ProviderConfig:
        model = os.environ.get("ANTHROPIC_MODEL", DEFAULT_CLAUDE_MODEL)
        return ProviderConfig("claude", model, _sdk_available("anthropic"), reason)

    if choice == "none":
        return ProviderConfig("none", None, False, "LLM_PROVIDER=none (deterministic only)")
    if choice == "openai":
        if not openai_opted_in:
            return ProviderConfig(
                "none",
                None,
                False,
                f"LLM_PROVIDER=openai ignored: {OPENAI_OPT_IN_ENV}=true is required",
            )
        return _openai_cfg("LLM_PROVIDER=openai")
    if choice == "claude":
        return _claude_cfg("LLM_PROVIDER=claude")

    # auto: Claude is the only approved provider. OpenAI is never auto-selected,
    # even when OPENAI_API_KEY is present.
    if has_claude_key:
        return _claude_cfg("auto: ANTHROPIC_API_KEY present")
    return ProviderConfig("none", None, False, "auto: no API key found in environment")


def _sdk_available(module: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(module) is not None


def generate(system_prompt: str, user_prompt: str,
             cfg: ProviderConfig | None = None,
             max_tokens: int = 1200,
             temperature: float = 0.4) -> str | None:
    """Return generated prose, or None if no provider is available / call fails.

    Numbers are NOT trusted from this output — the caller number-guards it.
    """
    cfg = cfg or resolve_provider()

    if cfg.provider == "none" or not cfg.available:
        logger.info("LLM disabled (%s, sdk_available=%s) — using deterministic fallback",
                    cfg.reason, cfg.available)
        return None

    try:
        if cfg.provider == "openai":
            return _generate_openai(system_prompt, user_prompt, cfg.model,
                                    max_tokens, temperature)
        if cfg.provider == "claude":
            return _generate_claude(system_prompt, user_prompt, cfg.model,
                                    max_tokens, temperature)
    except Exception as exc:  # noqa: BLE001 — never let the LLM break the report
        # Log the exception TYPE only; the message could echo prompt content.
        logger.warning("LLM call failed (%s: %s) — using deterministic fallback",
                       cfg.provider, type(exc).__name__)
        return None

    return None


def _generate_openai(system_prompt: str, user_prompt: str, model: str,
                     max_tokens: int, temperature: float) -> str:
    from openai import OpenAI
    client = OpenAI()  # reads OPENAI_API_KEY from env
    resp = client.chat.completions.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    usage = getattr(resp, "usage", None)
    logger.info("OpenAI %s ok (tokens: prompt=%s completion=%s)", model,
                getattr(usage, "prompt_tokens", "?"),
                getattr(usage, "completion_tokens", "?"))
    return resp.choices[0].message.content or ""


def _generate_claude(system_prompt: str, user_prompt: str, model: str,
                     max_tokens: int, temperature: float) -> str:
    import anthropic
    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env
    resp = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        temperature=temperature,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )
    usage = getattr(resp, "usage", None)
    logger.info("Claude %s ok (tokens: in=%s out=%s)", model,
                getattr(usage, "input_tokens", "?"),
                getattr(usage, "output_tokens", "?"))
    return "".join(block.text for block in resp.content if hasattr(block, "text"))
