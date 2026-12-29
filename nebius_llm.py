#!/usr/bin/env python3
"""Optional Nebius Token Factory LLM parser for LedgerTalk.

The deployed agent uses the local deterministic parser (zero cost).
LLM parsing is opt-in: set LEDGERTALK_USE_LLM=1 together with
NEBIUS_API_KEY. Output is strictly validated; any failure falls back
to the local parser. Keys come from the environment only — never
hardcode them. Environment variables must be exported; .env files
are not loaded automatically.
"""
import logging
import os

from bookkeeping import (
    build_system_prompt,
    extract_json_array,
    fallback_parse,
    local_today,
    merge_llm_with_rules,
    normalize_llm_entries,
    parse_date,
)

logger = logging.getLogger("ledgertalk")

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
NEBIUS_TIMEOUT_SECONDS = 15
NEBIUS_MAX_RETRIES = 1
NEBIUS_MAX_TOKENS = 1024
# Nebius serverless model with structured output support:
# https://nebius.com/models/Qwen/Qwen3-30B-A3B-Instruct-2507
DEFAULT_NEBIUS_MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507"


def nebius_parse(text, today=None):
    """Parse with Nebius Token Factory; raise if no key configured."""
    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("NEBIUS_API_KEY is not set")
    from openai import OpenAI  # optional dependency, only for this path

    today = parse_date(today or local_today())
    client = OpenAI(
        base_url=NEBIUS_BASE_URL,
        api_key=api_key,
        timeout=NEBIUS_TIMEOUT_SECONDS,
        max_retries=NEBIUS_MAX_RETRIES,
    )
    completion = client.chat.completions.create(
        model=os.getenv("NEBIUS_MODEL", DEFAULT_NEBIUS_MODEL),
        temperature=0,
        max_tokens=NEBIUS_MAX_TOKENS,
        messages=[
            {"role": "system", "content": build_system_prompt(today)},
            {"role": "user", "content": text},
        ],
    )
    content = completion.choices[0].message.content
    return normalize_llm_entries(extract_json_array(content), today)


def parse_with_fallback(text, today=None):
    """Nebius first when configured, local parser otherwise/on failure."""
    today = parse_date(today or local_today())
    local = fallback_parse(text, today)
    if not local:
        return []
    if os.getenv("NEBIUS_API_KEY", "").strip():
        try:
            return merge_llm_with_rules(nebius_parse(text, today), local)
        except Exception as exc:
            logger.warning("Nebius parse failed, using local parser: %s", type(exc).__name__)
    return local


if __name__ == "__main__":
    print(parse_with_fallback("买零食12.53晚饭18"))
