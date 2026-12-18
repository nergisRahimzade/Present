"""Talk to bought Agentverse agents over the Agent Chat Protocol, with fallback.

Each bought agent is configured only by an address in .env, so it can be
swapped without code changes:

    TTS_AGENT_ADDRESS      voice for the final script        fallback: macOS `say`
    PERSONA_AGENT_ADDRESS  audience angle vote (add-on)      fallback: "technical"
    SOURCE_AGENT_ADDRESS   reads pages our scraper can't     fallback: skip the link

Usage inside an agent module:

    chat = BoughtChat(agent)               # once, at import time
    reply = await chat.ask(ctx, "TTS", text, timeout=60)   # None -> use fallback

`ask` returns None (never raises) when the address is unset, when running in
local mode, on timeout, or on any send error, so callers just fall back.
Paid agents (Payment Protocol) are not handled here: if a bought agent asks
for payment, pay for it on Agentverse first or use the fallback.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from uuid import uuid4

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
       "SOURCE": "SOURCE_AGENT_ADDRESS"}


def address(kind: str) -> str:
    return os.getenv(ENV[kind], "").strip()


@dataclass
class Reply:
    text: str = ""
    uris: list[str] = field(default_factory=list)


class BoughtChat:
    """Chat-protocol endpoint of one of our agents.

    Replies from bought agents we are waiting on resolve `ask()`. Any other
    chat message (an ASI:One user, another team's agent) goes to `on_user`,
    whose returned text is sent back.
    """

    def __init__(self, agent, on_user=None):
        self._waiting: dict[str, asyncio.Future] = {}
        self._on_user = on_user
        proto = Protocol(spec=chat_protocol_spec)

        @proto.on_message(ChatMessage)
        async def _on_chat(ctx: Context, sender: str, msg: ChatMessage):
            await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id,
                                                       timestamp=datetime.now(timezone.utc)))
            fut = self._waiting.get(sender)
            if not fut or fut.done():
                text = msg.text().strip()
                if self._on_user and text:
                    try:
                        answer = await self._on_user(ctx, sender, text)
                    except Exception as exc:
                        ctx.logger.exception("chat handler failed")
                        answer = f"Sorry, something went wrong: {type(exc).__name__}: {exc}"
                    await ctx.send(sender, ChatMessage(
                        content=[TextContent(type="text", text=answer)], msg_id=uuid4()))
                return
            reply = Reply(text=msg.text())
            for c in msg.content:
                if isinstance(c, ResourceContent):
                    res = c.resource if isinstance(c.resource, list) else [c.resource]
                    reply.uris.extend(r.uri for r in res)
            if reply.text or reply.uris:
                fut.set_result(reply)

        @proto.on_message(ChatAcknowledgement)
        async def _on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
            return None

        agent.include(proto, publish_manifest=AGENT_MODE == "mailbox")

    async def ask(self, ctx: Context, kind: str, text: str, timeout: float = 45) -> Reply | None:
        addr = address(kind)
        if not addr:
            return None
        timeout = min(timeout, float(os.getenv("BOUGHT_TIMEOUT_SEC", timeout)))
        if AGENT_MODE != "mailbox" and addr not in local_peers():
            ctx.logger.warning(f"{ENV[kind]} set but AGENT_MODE=local: using fallback")
            return None
        fut = asyncio.get_running_loop().create_future()
        self._waiting[addr] = fut
        try:
            await ctx.send(addr, ChatMessage(content=[TextContent(type="text", text=text)],
                                             msg_id=uuid4()))
            return await asyncio.wait_for(fut, timeout)
        except Exception as exc:  # timeout, unreachable, bad reply
            ctx.logger.warning(f"Bought {kind} agent failed ({type(exc).__name__}): fallback")
            return None
        finally:
            self._waiting.pop(addr, None)
