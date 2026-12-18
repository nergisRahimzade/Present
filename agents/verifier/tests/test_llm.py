"""llm.py: temperature 0, JSON validation, one retry, typed errors (spec §10.2)."""

import json

import httpx
import pytest
from agents.verifier.llm import LLMClient, LLMError, LLMTimeout, _json_in
from pydantic import BaseModel


class Out(BaseModel):
    answer: str


def client(handler) -> LLMClient:
    return LLMClient(provider="asi1", api_key="test", transport=httpx.MockTransport(handler))


def reply(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


@pytest.fixture(autouse=True)
def no_backoff(monkeypatch):
    monkeypatch.setattr("agents.verifier.llm.RETRY_BACKOFF_S", 0)


async def test_temperature_zero_and_validated_json() -> None:
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return reply('```json\n{"answer": "ok"}\n```')

    assert await client(handler).complete_json("sys", "user", Out) == {"answer": "ok"}
    assert bodies[0]["temperature"] == 0
    assert bodies[0]["messages"][0]["role"] == "system"


async def test_invalid_json_is_retried_once_then_raises() -> None:
    replies = iter([reply("not json"), reply('{"answer": "fixed"}')])
    assert await client(lambda r: next(replies)).complete_json("s", "u", Out) == {"answer": "fixed"}

    with pytest.raises(LLMError):
        await client(lambda r: reply("still not json")).complete_json("s", "u", Out)


async def test_timeout_twice_raises_llm_timeout() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(LLMTimeout):
        await client(handler).complete_json("s", "u", Out)
    assert len(calls) == 2


async def test_no_key_raises(monkeypatch) -> None:
    for name in ("LLM_API_KEY", "ASI_ONE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(LLMError):
        await LLMClient(provider="asi1", api_key="").complete_json("s", "u", Out)


def test_json_in_prose() -> None:
    assert _json_in('Sure! {"a": 1} hope it helps') == '{"a": 1}'
