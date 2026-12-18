"""BoughtChat must give each job its own bought-agent reply, even when jobs overlap.

Run: .venv/bin/python -m pytest tests/test_bought_chat.py -q
"""

import asyncio
import logging
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TTS = "agent1qtestboughttts000000000000000000000000000000000000000000000"


class FakeAgent:
    def include(self, proto, publish_manifest=False):
        self.proto = proto


class FakeCtx:
    """Stands in for a uAgents Context; `sent` records outgoing (to, msg, session)."""

    def __init__(self, session, sent):
        self.session = session
        self.sent = sent
        self.logger = logging.getLogger("test")

    async def send(self, to, msg):
        self.sent.append((to, msg, self.session))


def _setup(monkeypatch):
    monkeypatch.setenv("TTS_AGENT_ADDRESS", TTS)
    monkeypatch.setenv("LOCAL_PEERS", f"{TTS}=http://127.0.0.1:1/submit")
    from shared.bought import BoughtChat
    return BoughtChat(FakeAgent())


def _reply(text):
    from uagents_core.contrib.protocols.chat import ChatMessage, TextContent
    return ChatMessage(content=[TextContent(type="text", text=text)])


def _requests(sent):
    from uagents_core.contrib.protocols.chat import ChatMessage
    return [(m.text(), s) for to, m, s in sent if to == TTS and isinstance(m, ChatMessage)]


def test_overlapping_jobs_each_get_their_own_audio(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        sent = []
        a, b = uuid.uuid4(), uuid.uuid4()
        task_a = asyncio.create_task(chat.ask(FakeCtx(a, sent), "TTS", "script A", timeout=5))
        task_b = asyncio.create_task(chat.ask(FakeCtx(b, sent), "TTS", "script B", timeout=5))
        await asyncio.sleep(0.05)
        # only one request is in flight; B waits for A
        assert _requests(sent) == [("script A", a)]
        # a stray answer in B's session must not complete A
        await chat.handle_chat(FakeCtx(b, []), TTS, _reply("https://x/B-early.mp3"))
        await chat.handle_chat(FakeCtx(a, []), TTS, _reply("https://x/A.mp3"))
        await asyncio.sleep(0.05)
        assert _requests(sent)[-1] == ("script B", b)
        await chat.handle_chat(FakeCtx(b, []), TTS, _reply("https://x/B.mp3"))
        return (await task_a).text, (await task_b).text

    ra, rb = asyncio.run(run())
    assert ra == "https://x/A.mp3" and rb == "https://x/B.mp3"


def test_late_reply_to_timed_out_request_is_dropped(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        sent = []
        a, b = uuid.uuid4(), uuid.uuid4()
        assert await chat.ask(FakeCtx(a, sent), "TTS", "script A", timeout=0.2) is None
        task_b = asyncio.create_task(chat.ask(FakeCtx(b, sent), "TTS", "script B", timeout=2))
        await asyncio.sleep(0.05)
        await chat.handle_chat(FakeCtx(a, []), TTS, _reply("https://x/A-late.mp3"))
        await chat.handle_chat(FakeCtx(b, []), TTS, _reply("https://x/B.mp3"))
        return (await task_b).text

    assert asyncio.run(run()) == "https://x/B.mp3"


def test_reply_from_a_new_session_is_accepted(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        task = asyncio.create_task(chat.ask(FakeCtx(uuid.uuid4(), []), "TTS", "s", timeout=2))
        await asyncio.sleep(0.05)
        await chat.handle_chat(FakeCtx(uuid.uuid4(), []), TTS, _reply("https://x/ok.mp3"))
        return (await task).text

    assert asyncio.run(run()) == "https://x/ok.mp3"
