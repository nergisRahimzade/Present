"""Test double for a bought chat-protocol agent (used by smoke_test.py).

Replies to each ChatMessage with the next of FAKE_REPLIES ("|"-separated, cycled).
Run: FAKE_PORT=18010 FAKE_SEED=... FAKE_REPLIES="a|b" python tests/fake_bought_agent.py
"""

import itertools
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from uagents import Agent, Context, Protocol  # noqa: E402
from uagents_core.contrib.protocols.chat import (  # noqa: E402
    ChatAcknowledgement, ChatMessage, TextContent, chat_protocol_spec)
from uagents_core.registration import AgentRegistrationPolicy  # noqa: E402

from shared.config import _local_resolver  # noqa: E402


class _NoRegistration(AgentRegistrationPolicy):
    async def register(self, *args, **kwargs):
        return None


port = int(os.environ["FAKE_PORT"])
agent = Agent(name="fake-bought", seed=os.environ["FAKE_SEED"], port=port,
              endpoint=[f"http://127.0.0.1:{port}/submit"], resolve=_local_resolver(),
              registration_policy=_NoRegistration(), publish_agent_details=False,
              enable_agent_inspector=False, report_events=False)
proto = Protocol(spec=chat_protocol_spec)
replies = itertools.cycle(os.environ["FAKE_REPLIES"].split("|"))


@proto.on_message(ChatMessage)
async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
    await ctx.send(sender, ChatAcknowledgement(acknowledged_msg_id=msg.msg_id))
    await ctx.send(sender, ChatMessage(content=[TextContent(type="text",
                                                            text=next(replies))]))


@proto.on_message(ChatAcknowledgement)
async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    return None


agent.include(proto)

if __name__ == "__main__":
    agent.run()
