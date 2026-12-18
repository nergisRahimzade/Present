"""Send one chat message to one of our agents, print the reply, exit.

PROBE_PORT=18012 PROBE_SEED=... PROBE_TARGET=agent1q... PROBE_TEXT="..." \
    python tests/chat_probe.py
Used by smoke_test.py to check what ASI:One users see.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
# Replies contain symbols like ✓. On Windows a piped stdout is cp1252, so print()
# would raise, os._exit() below would never run, and the probe would hang until the
# smoke test's timeout. Always write UTF-8.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from uagents import Agent, Context, Protocol  # noqa: E402
from uagents_core.contrib.protocols.chat import (  # noqa: E402
    ChatAcknowledgement, ChatMessage, TextContent, chat_protocol_spec)
from uagents_core.registration import AgentRegistrationPolicy  # noqa: E402

from shared.config import _local_resolver  # noqa: E402


class _NoRegistration(AgentRegistrationPolicy):
    async def register(self, *args, **kwargs):
        return None


port = int(os.environ["PROBE_PORT"])
agent = Agent(name="chat-probe", seed=os.environ["PROBE_SEED"], port=port,
              endpoint=[f"http://127.0.0.1:{port}/submit"], resolve=_local_resolver(),
              registration_policy=_NoRegistration(), publish_agent_details=False,
              enable_agent_inspector=False, report_events=False)
proto = Protocol(spec=chat_protocol_spec)


@agent.on_event("startup")
async def start(ctx: Context):
    await ctx.send(os.environ["PROBE_TARGET"],
                   ChatMessage(content=[TextContent(type="text", text=os.environ["PROBE_TEXT"])]))


@proto.on_message(ChatMessage)
async def on_chat(ctx: Context, sender: str, msg: ChatMessage):
    try:
        print("REPLY:", msg.text(), flush=True)
    finally:
        os._exit(0)  # exit even if printing fails, so the caller never waits for a timeout


@proto.on_message(ChatAcknowledgement)
async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
    return None


agent.include(proto)

if __name__ == "__main__":
    agent.run()
