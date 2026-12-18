"""Register the pipeline agents on Agentverse in one go.

    .venv/bin/python scripts/register_agents.py            # register all four
    .venv/bin/python scripts/register_agents.py --check    # only show what's missing
    .venv/bin/python scripts/register_agents.py scraper    # just one

Needs in .env: AGENTVERSE_API_KEY and SCRAPER_SEED, PITCH_SEED, VERIFIER_SEED,
TTS_SEED (any long secret phrase each; the seed *is* the agent's identity, so
keep them and never share them). Handles default to @present-scraper etc.;
override with SCRAPER_HANDLE etc.

This proves each address to Agentverse and publishes its profile (name,
@handle, description, README from docs/agents/<name>.md). To be reachable
on ASI:One, the agents must then be running with AGENT_MODE=mailbox
(scripts/dev.sh); they reconnect themselves at startup.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["AGENT_MODE"] = "mailbox"  # before importing shared.config

from shared import config  # noqa: E402

NAMES = ["scraper", "pitch", "verifier"]  # the 3 submitted agents; add "tts" to register it
# Every agent the pipeline runs in mailbox mode needs its own seed, so the
# check covers all of them, not only the ones being registered.
ALL_AGENTS = ["scraper", "pitch", "verifier", "tts"]


def missing(names: list[str]) -> list[str]:
    out = [] if os.getenv("AGENTVERSE_API_KEY") else ["AGENTVERSE_API_KEY"]
    for n in dict.fromkeys([*names, *ALL_AGENTS]):
        try:
            config.seed_for(n)
        except RuntimeError:
            where = f"agents/{n}/.env AGENT_SEED_PHRASE or " if n in config.AGENT_DIRS else ""
            out.append(f"{where}{n.upper()}_SEED")
    return out


async def register(name: str) -> bool:
    from fetch_hackkit.register import connect_mailbox, validate_handle

    validate_handle(config.handle_for(name))
    agent = config.make_agent(name)
    result = await connect_mailbox(agent)
    status = "OK  " if result.ok else "FAIL"
    print(f"{status} {name:9} @{config.handle_for(name):20} {agent.address}")
    print(f"     {result.profile_url}" + (f"\n     {result.detail}" if result.detail else ""))
    return result.ok


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    names = args or NAMES
    unknown = set(names) - set(NAMES) - {"tts"}
    if unknown:
        print(f"Unknown agent(s): {', '.join(unknown)}. Choose from {', '.join(NAMES)}.")
        return 2
    gaps = missing(names)
    if gaps:
        print("Fill these in .env first: " + ", ".join(gaps))
        return 1
    try:
        config.check_unique_seeds(ALL_AGENTS)
    except RuntimeError as exc:
        print(exc)
        return 1
    if "--check" in sys.argv:
        for n in names:
            print(f"{n:9} @{config.handle_for(n):20} {config.address_for(n)}")
        return 0
    results = [asyncio.run(register(n)) for n in names]
    print("\nPut the addresses above in README.md's Agents table for the submission.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
