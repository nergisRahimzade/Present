"""Minimal ASI:One client (OpenAI-compatible chat completions).

Reads ASI_ONE_API_KEY (or LLM_API_KEY) and optional ASI_ONE_MODEL from .env.
Agents call `available()` first and fall back to rule-based stubs without a key.
"""

from __future__ import annotations

import json
import os
import re

import httpx

from shared import config  # noqa: F401  (loads .env)

BASE_URL = os.getenv("ASI_ONE_BASE_URL", "https://api.asi1.ai/v1").rstrip("/")


class LLMError(RuntimeError):
    pass


def _key() -> str:
    return os.getenv("ASI_ONE_API_KEY") or os.getenv("LLM_API_KEY") or ""


def available() -> bool:
    return bool(_key())


async def chat(messages: list[dict], *, model: str | None = None, temperature: float = 0.2,
               timeout: float = 60) -> str:
    if not available():
        raise LLMError("No ASI_ONE_API_KEY or LLM_API_KEY in .env")
    body = {
        "model": model or os.getenv("ASI_ONE_MODEL", "asi1"),
        "messages": messages,
        "temperature": temperature,
    }
    headers = {"Authorization": f"Bearer {_key()}"}
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(f"{BASE_URL}/chat/completions", json=body, headers=headers)
    if resp.status_code >= 400:
        raise LLMError(f"ASI:One HTTP {resp.status_code}: {resp.text[:300]}")
    return resp.json()["choices"][0]["message"]["content"]


async def chat_json(messages: list[dict], **kwargs):
    """Ask for JSON and parse it, tolerating ```json fences around the answer."""
    text = await chat(messages, **kwargs)
    match = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    raw = match.group(1) if match else text
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise LLMError(f"LLM did not return valid JSON: {text[:300]}") from exc


if __name__ == "__main__":  # python -m shared.llm  -> checks the key with one tiny call
    import asyncio
    import sys

    if not available():
        sys.exit("No ASI_ONE_API_KEY or LLM_API_KEY in .env (is the file saved?)")
    try:
        answer = asyncio.run(chat([{"role": "user", "content": "Reply with the word OK."}],
                                  timeout=30))
        print(f"ASI:One key works. Model said: {answer.strip()[:40]}")
    except LLMError as exc:
        sys.exit(f"ASI:One key check failed: {exc}")
