"""Talk to bought Agentverse agents over the Agent Chat Protocol, with fallback.

Each bought agent is configured only by an address in .env, so it can be
swapped without code changes:

    TTS_AGENT_ADDRESS      voice for the final script        fallback: macOS `say`
    PERSONA_AGENT_ADDRESS  audience angle vote (add-on)      fallback: "technical"
    SOURCE_AGENT_ADDRESS   reads pages our scraper can't     fallback: skip the link
    JUDGE_AGENT_ADDRESS    5 questions for Q&A prep          fallback: judge_error
    SLIDES_AGENT_ADDRESS   a .pptx deck from the script      fallback: slides_error

Usage inside an agent module:

    chat = BoughtChat(agent)               # once, at import time
    reply = await chat.ask(ctx, "TTS", text, timeout=60)   # None -> use fallback

`ask` returns None (never raises) when the address is unset, when running in
local mode, on timeout, or on any send error, so callers just fall back.
`ask_or_raise` is the same but raises BoughtError with a short reason to show.
Paid agents (Payment Protocol) are not handled here: if a bought agent asks
for payment, pay for it on Agentverse first or use the fallback.
"""

from __future__ import annotations

import asyncio
import copy
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import UUID, uuid4

from uagents import Context, Protocol
from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    ResourceContent,
    TextContent,
    chat_protocol_spec,
)

from shared.config import AGENT_MODE, local_peers

ENV = {"TTS": "TTS_AGENT_ADDRESS", "PERSONA": "PERSONA_AGENT_ADDRESS",
       "SOURCE": "SOURCE_AGENT_ADDRESS", "JUDGE": "JUDGE_AGENT_ADDRESS",
       "SLIDES": "SLIDES_AGENT_ADDRESS"}


def address(kind: str) -> str:
    return os.getenv(ENV[kind], "").strip()


class BoughtError(RuntimeError):
    """No reply. The message is a short reason to show a user, e.g. "timed out"."""


@dataclass
class Reply:
    text: str = ""
    uris: list[str] = field(default_factory=list)


class BoughtChat:
    """Chat-protocol endpoint of one of our agents.

    Replies from bought agents resolve `ask()`. Any other chat message (an ASI:One
    user, another team's agent) goes to `on_user`, whose returned text is sent back.

    Matching replies to requests: the chat protocol has no reply-to id, so every
    request is sent in its own brand-new session, and a reply is accepted only if
    it comes from that agent *in that session*. uAgents replies from inside a
    handler keep the session, so normal answers match. Anything else (a late
    answer to a timed-out request, an answer in another or a new session) is
    dropped, and the caller falls back after its timeout. A wrong job never gets
    someone else's audio.
    """

    def __init__(self, agent, on_user=None):
        self._pending: dict[UUID, tuple[str, asyncio.Future]] = {}
        self._on_user = on_user
        proto = Protocol(spec=chat_protocol_spec)

        @proto.on_message(ChatMessage)
        async def _on_chat(ctx: Context, sender: str, msg: ChatMessage):
            await self.handle_chat(ctx, sender, msg)

        @proto.on_message(ChatAcknowledgement)
        async def _on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
            return None

        agent.include(proto, publish_manifest=AGENT_MODE == "mailbox")

    async def handle_chat(self, ctx: Context, sender: str, msg: ChatMessage) -> None:
        await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id,
                                                   timestamp=datetime.now(timezone.utc)))
        pending = self._pending.get(ctx.session)
        if pending and pending[0] == sender and not pending[1].done():
            reply = Reply(text=msg.text())
            for c in msg.content:
                if isinstance(c, ResourceContent):
                    res = c.resource if isinstance(c.resource, list) else [c.resource]
                    reply.uris.extend(r.uri for r in res)
            if reply.text or reply.uris:
                pending[1].set_result(reply)
            return
        if sender in {address(k) for k in ENV}:  # a bought agent we can't match: drop it
            ctx.logger.info(f"Dropped an unmatched reply from {sender[:16]}...")
            return
        text = msg.text().strip()
        if self._on_user and text:
            try:
                answer = await self._on_user(ctx, sender, text)
            except Exception as exc:
                ctx.logger.exception("chat handler failed")
                answer = f"Sorry, something went wrong: {type(exc).__name__}: {exc}"
            await ctx.send(sender, ChatMessage(
                content=[TextContent(type="text", text=answer)], msg_id=uuid4()))

    async def ask(self, ctx: Context, kind: str, text: str, timeout: float = 45) -> Reply | None:
        try:
            return await self.ask_or_raise(ctx, kind, text, timeout)
        except BoughtError:  # already logged
            return None

    async def ask_or_raise(self, ctx: Context, kind: str, text: str, timeout: float = 45) -> Reply:
        addr = address(kind)
        if not addr:
            raise BoughtError("no agent address set")
        timeout = min(timeout, float(os.getenv("BOUGHT_TIMEOUT_SEC", timeout)))
        if AGENT_MODE != "mailbox" and addr not in local_peers():
            ctx.logger.warning(f"{ENV[kind]} set but AGENT_MODE=local: using fallback")
            raise BoughtError("needs AGENT_MODE=mailbox")
        session = uuid4()
        fut = asyncio.get_running_loop().create_future()
        self._pending[session] = (addr, fut)
        try:
            await _with_session(ctx, session).send(
                addr, ChatMessage(content=[TextContent(type="text", text=text)], msg_id=uuid4()))
            return await asyncio.wait_for(fut, timeout)
        except Exception as exc:  # timeout, unreachable, bad reply
            ctx.logger.warning(f"Bought {kind} agent failed ({type(exc).__name__}): fallback")
            timed_out = isinstance(exc, asyncio.TimeoutError)
            raise BoughtError("timed out" if timed_out else "could not reach the agent") from exc
        finally:
            self._pending.pop(session, None)


def _with_session(ctx: Context, session: UUID) -> Context:
    """A copy of ctx that sends in `session` (uAgents has no public API for this)."""
    clone = copy.copy(ctx)
    clone._session = session
    if hasattr(ctx, "_outbound_messages"):
        clone._outbound_messages = {}
    return clone
