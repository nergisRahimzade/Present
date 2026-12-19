"""BoughtChat must give each job its own bought-agent reply, or none at all.

Every request goes out in its own new session; only a reply from that agent in
that session counts. Anything ambiguous is dropped, so the caller falls back.

Run: .venv/bin/python -m pytest tests/test_bought_chat.py -q
"""

import asyncio
import copy
import logging
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TTS = "agent1qtestboughttts000000000000000000000000000000000000000000000"
OTHER = "agent1qsomeoneelse0000000000000000000000000000000000000000000000"


class FakeAgent:
    def include(self, proto, publish_manifest=False):
        self.proto = proto


class FakeCtx:
    """Stands in for a uAgents Context; `sent` records outgoing (to, msg, session)."""

    def __init__(self, session, sent):
        self._session = session
        self.sent = sent
        self.logger = logging.getLogger("test")

    @property
    def session(self):
        return self._session

    async def send(self, to, msg):
        self.sent.append((to, msg, self._session))

    def __copy__(self):
        new = FakeCtx(self._session, self.sent)
        return new


def _setup(monkeypatch):
    monkeypatch.setenv("TTS_AGENT_ADDRESS", TTS)
    monkeypatch.setenv("LOCAL_PEERS", f"{TTS}=http://127.0.0.1:1/submit")
    from shared.bought import BoughtChat
    return BoughtChat(FakeAgent())


def _reply(text):
    from uagents_core.contrib.protocols.chat import ChatMessage, TextContent
    return ChatMessage(content=[TextContent(type="text", text=text)])


def _requests(sent):
    """[(text, session)] of chat requests sent to the bought TTS agent."""
    from uagents_core.contrib.protocols.chat import ChatMessage
    return [(m.text(), s) for to, m, s in sent if to == TTS and isinstance(m, ChatMessage)]


async def _answer(chat, session, text, sender=TTS):
    await chat.handle_chat(FakeCtx(session, []), sender, _reply(text))


def test_each_request_gets_its_own_session(monkeypatch):
    chat = _setup(monkeypatch)
    job = uuid.uuid4()

    async def run():
        sent = []
        t1 = asyncio.create_task(chat.ask(FakeCtx(job, sent), "TTS", "A", timeout=2))
        t2 = asyncio.create_task(chat.ask(FakeCtx(job, sent), "TTS", "B", timeout=2))
        await asyncio.sleep(0.05)
        (ta, sa), (tb, sb) = _requests(sent)
        assert sa != sb and job not in (sa, sb)
        await _answer(chat, sb, "https://x/B.mp3")  # out of order on purpose
        await _answer(chat, sa, "https://x/A.mp3")
        return (await t1).text, (await t2).text

    assert asyncio.run(run()) == ("https://x/A.mp3", "https://x/B.mp3")


def test_late_reply_in_the_old_session_is_dropped(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        sent = []
        assert await chat.ask(FakeCtx(uuid.uuid4(), sent), "TTS", "A", timeout=0.2) is None
        old = _requests(sent)[0][1]
        task_b = asyncio.create_task(chat.ask(FakeCtx(uuid.uuid4(), sent), "TTS", "B",
                                              timeout=0.5))
        await asyncio.sleep(0.05)
        await _answer(chat, old, "https://x/A-late.mp3")
        return await task_b

    assert asyncio.run(run()) is None  # B falls back; it never gets A's audio


def test_late_reply_in_a_new_session_is_dropped(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        sent = []
        assert await chat.ask(FakeCtx(uuid.uuid4(), sent), "TTS", "A", timeout=0.2) is None
        task_b = asyncio.create_task(chat.ask(FakeCtx(uuid.uuid4(), sent), "TTS", "B",
                                              timeout=0.5))
        await asyncio.sleep(0.05)
        await _answer(chat, uuid.uuid4(), "https://x/A-late.mp3")
        return await task_b

    assert asyncio.run(run()) is None


def test_late_reply_in_a_reused_job_session_is_dropped(monkeypatch):
    """Same job asks twice (e.g. two links); the first answer arrives late in the job's session."""
    chat = _setup(monkeypatch)
    job = uuid.uuid4()

    async def run():
        sent = []
        assert await chat.ask(FakeCtx(job, sent), "TTS", "A", timeout=0.2) is None
        task_b = asyncio.create_task(chat.ask(FakeCtx(job, sent), "TTS", "B", timeout=0.5))
        await asyncio.sleep(0.05)
        await _answer(chat, job, "https://x/A-late.mp3")
        await _answer(chat, _requests(sent)[0][1], "https://x/A-late-2.mp3")
        return await task_b

    assert asyncio.run(run()) is None


def test_right_session_wrong_sender_is_dropped(monkeypatch):
    chat = _setup(monkeypatch)

    async def run():
        sent = []
        task = asyncio.create_task(chat.ask(FakeCtx(uuid.uuid4(), sent), "TTS", "A",
                                            timeout=0.5))
        await asyncio.sleep(0.05)
        await _answer(chat, _requests(sent)[0][1], "https://x/spoof.mp3", sender=OTHER)
        return await task

    assert asyncio.run(run()) is None


def test_ask_or_raise_gives_a_short_reason(monkeypatch):
    chat = _setup(monkeypatch)
    from shared.bought import BoughtError
    ask = lambda: asyncio.run(  # noqa: E731
        chat.ask_or_raise(FakeCtx(uuid.uuid4(), []), "TTS", "A", timeout=0.05))
    with pytest.raises(BoughtError, match="^timed out$"):
        ask()
    monkeypatch.setenv("TTS_AGENT_ADDRESS", "")
    with pytest.raises(BoughtError, match="^no agent address set$"):
        ask()


def test_copy_of_real_context_sends_in_new_session():
    """_with_session must not change the caller's own context."""
    from shared.bought import _with_session

    ctx = FakeCtx(uuid.uuid4(), [])
    new = uuid.uuid4()
    clone = _with_session(ctx, new)
    assert clone.session == new and ctx.session != new
    assert copy.copy(ctx).session == ctx.session
