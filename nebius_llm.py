#!/usr/bin/env python3
"""Optional Nebius Token Factory LLM parser for LedgerTalk.

The deployed agent uses the local deterministic parser (zero cost).
When NEBIUS_API_KEY is set, this module can parse messier phrasing
through Nebius Token Factory's OpenAI-compatible API, falling back
to the local parser on any failure. Key comes from the environment
only — never hardcode it.
"""
import datetime as dt
import os

from bookkeeping import build_system_prompt, extract_json_array, fallback_parse, normalize_llm_entries

NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1/"
NEBIUS_MODEL = os.getenv("NEBIUS_MODEL", "moonshotai/Kimi-K2.5")


def nebius_parse(text, today=None):
    """Parse with Nebius Token Factory; raise if no key configured."""
    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("NEBIUS_API_KEY is not set")
    from openai import OpenAI  # optional dependency, only for this path

    today = today or dt.date.today()
    client = OpenAI(base_url=NEBIUS_BASE_URL, api_key=api_key)
    completion = client.chat.completions.create(
        model=NEBIUS_MODEL,
        temperature=0,
        messages=[
            {"role": "system", "content": build_system_prompt(today)},
            {"role": "user", "content": text},
        ],
    )
    content = completion.choices[0].message.content
    return normalize_llm_entries(extract_json_array(content), today)


def parse_with_fallback(text, today=None):
    """Nebius first when configured, local parser otherwise/on failure."""
    today = today or dt.date.today()
    if os.getenv("NEBIUS_API_KEY", "").strip():
        try:
            return nebius_parse(text, today)
        except Exception:
            pass
    return fallback_parse(text, today)


if __name__ == "__main__":
    print(parse_with_fallback("买零食12.53晚饭18"))
