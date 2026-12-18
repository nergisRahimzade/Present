"""Provider-agnostic LLM wrapper: complete_json() and embed(), nothing else.

- complete_json(system, user, schema): one chat completion at temperature 0, the
  reply parsed as JSON and validated with the pydantic schema. Timeout
  LLM_TIMEOUT_S; one retry (with the validation error fed back for bad JSON);
  then LLMError (LLMTimeout for a timeout), which the caller handles.
- embed(texts): an L2-normalised matrix, one row per text.

LLM_PROVIDER picks the chat API (asi1 by default, or openai; both speak the
OpenAI chat format, so plain httpx is enough). ASI:One has no embeddings
endpoint, so embeddings come from a small local model (model2vec) unless
EMBED_MODEL names an OpenAI embedding model.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any

import httpx
import numpy as np
from pydantic import BaseModel, ValidationError

from .config import DEFAULT_EMBED_MODEL, LLM_TIMEOUT_S

# provider -> (base URL, env vars that may hold the key, default model)
PROVIDERS = {
    "asi1": ("https://api.asi1.ai/v1", ("ASI_ONE_API_KEY", "LLM_API_KEY"), "asi1"),
    "openai": ("https://api.openai.com/v1", ("LLM_API_KEY", "OPENAI_API_KEY"), "gpt-4o-mini"),
}
RETRY_BACKOFF_S = 1.0


class LLMError(RuntimeError):
    """The LLM gave no usable answer after the retry."""


class LLMTimeout(LLMError):
    """The LLM didn't answer within LLM_TIMEOUT_S, twice."""


def _provider() -> str:
    name = os.getenv("LLM_PROVIDER", "asi1").lower()
    if name not in PROVIDERS:
        raise LLMError(f"Unknown LLM_PROVIDER {name!r}; use one of {', '.join(PROVIDERS)}")
    return name


def _key(provider: str) -> str:
    return next((os.environ[k] for k in PROVIDERS[provider][1] if os.getenv(k)), "")


def available() -> bool:
    """True if the chosen provider has an API key."""
    try:
        return bool(_key(_provider()))
    except LLMError:
        return False


def _json_in(text: str) -> str:
    """The JSON object in a reply, tolerating ```json fences and prose around it."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        return fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    return text[start : end + 1] if start != -1 and end > start else text


class LLMClient:
    """Chat completions over httpx. Tests pass a fake with the same complete_json()."""

    def __init__(
        self,
        provider: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout: float = LLM_TIMEOUT_S,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.provider = provider or _provider()
        base_url, _, default_model = PROVIDERS[self.provider]
        self.base_url = base_url
        self.model = model or os.getenv("LLM_MODEL") or os.getenv("ASI_ONE_MODEL") or default_model
        self.api_key = api_key or _key(self.provider)
        self.timeout = timeout
        self.transport = transport

    async def _chat(self, messages: list[dict[str, str]]) -> str:
        body = {"model": self.model, "messages": messages, "temperature": 0}
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(timeout=self.timeout, transport=self.transport) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions", json=body, headers=headers
            )
        if resp.status_code >= 400:
            raise LLMError(f"{self.provider} HTTP {resp.status_code}: {resp.text[:200]}")
        return resp.json()["choices"][0]["message"]["content"] or ""

    async def complete_json(
        self, system: str, user: str, schema: type[BaseModel]
    ) -> dict[str, Any]:
        """The reply as a dict that validates against schema. Raises LLMError."""
        if not self.api_key:
            raise LLMError(f"No API key for LLM_PROVIDER={self.provider} (set LLM_API_KEY)")
        instructions = (
            "Reply with only a JSON object matching this JSON schema, no prose:\n"
            + json.dumps(schema.model_json_schema())
        )
        messages = [
            {"role": "system", "content": f"{system}\n\n{instructions}"},
            {"role": "user", "content": user},
        ]
        problem = ""
        for attempt in range(2):
            if attempt:
                await asyncio.sleep(RETRY_BACKOFF_S)
            try:
                text = await self._chat(messages)
            except httpx.TimeoutException:
                problem = "timeout"
                continue
            except (httpx.HTTPError, LLMError, KeyError, ValueError) as exc:
                problem = f"{type(exc).__name__}: {exc}"
                continue
            try:
                return schema.model_validate_json(_json_in(text)).model_dump()
            except ValidationError as exc:
                problem = f"invalid JSON: {str(exc)[:200]}"
                messages = [
                    *messages,
                    {"role": "assistant", "content": text},
                    {"role": "user", "content": f"That was invalid: {exc}. Reply with valid JSON."},
                ]
        if problem == "timeout":
            raise LLMTimeout(f"no answer within {self.timeout:.0f} s (tried twice)")
        raise LLMError(problem)


_client: LLMClient | None = None


def default_client() -> LLMClient:
    global _client
    if _client is None:
        _client = LLMClient()
    return _client


async def complete_json(system: str, user: str, schema: type[BaseModel]) -> dict[str, Any]:
    return await default_client().complete_json(system, user, schema)


# --- Embeddings -------------------------------------------------------------------

_local_model: Any = None


def _unit_rows(vectors: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def _local_encode(texts: list[str], model_name: str) -> np.ndarray:
    global _local_model
    if _local_model is None:
        from model2vec import StaticModel  # first load downloads ~30 MB

        _local_model = StaticModel.from_pretrained(model_name)
    return np.asarray(_local_model.encode(texts), dtype=float)


async def _openai_embed(texts: list[str], model: str) -> np.ndarray:
    key = os.getenv("EMBEDDING_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
    async with httpx.AsyncClient(timeout=LLM_TIMEOUT_S) as client:
        resp = await client.post(
            "https://api.openai.com/v1/embeddings",
            json={"model": model, "input": texts},
            headers={"Authorization": f"Bearer {key}"},
        )
    if resp.status_code >= 400:
        raise LLMError(f"embeddings HTTP {resp.status_code}: {resp.text[:200]}")
    return np.asarray([row["embedding"] for row in resp.json()["data"]], dtype=float)


async def embed(texts: list[str]) -> np.ndarray:
    """One L2-normalised row per text. Raises LLMError if no model can load."""
    if not texts:
        return np.zeros((0, 0))
    model = os.getenv("EMBED_MODEL") or DEFAULT_EMBED_MODEL
    try:
        if model.startswith("text-embedding"):
            vectors = await _openai_embed(texts, model)
        else:
            vectors = await asyncio.to_thread(_local_encode, texts, model)
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(f"embeddings unavailable: {type(exc).__name__}: {exc}") from exc
    return _unit_rows(vectors)
