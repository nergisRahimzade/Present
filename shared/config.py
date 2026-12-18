"""Ports, seeds, addresses and agent factory shared by the pipeline agents.

Two modes, chosen by AGENT_MODE in .env:
- "local" (default): agents talk to each other over localhost; no Agentverse
  registration, no network needed. Use this for development and the smoke test.
  Bought agents are skipped (their replies could not reach us) and every step
  uses its fallback.
- "mailbox": agents run on this laptop but are reachable through Agentverse,
  so ASI:One can find them and bought agents can reply. Needs real
  SCRAPER_SEED / PITCH_SEED / VERIFIER_SEED / TTS_SEED and AGENTVERSE_API_KEY.
"""


from __future__ import annotations

import asyncio
try:
    asyncio.get_event_loop()
except RuntimeError:
    asyncio.set_event_loop(asyncio.new_event_loop())

import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

# Coby's template keeps secrets in agents/<name>/.env (AGENT_SEED_PHRASE,
# ASI_ONE_API_KEY, AGENTVERSE_API_KEY). Read those too so each secret only has
# to be filled in once, in whichever place the team uses.
AGENT_DIRS = {"scraper": "scraper", "pitch": "pitch", "verifier": "verifier"}


def _agent_env(name: str) -> dict:
    if os.getenv("PRESENT_IGNORE_AGENT_ENV"):  # tests use throwaway seeds
        return {}
    d = AGENT_DIRS.get(name)
    path = ROOT / "agents" / d / ".env" if d else None
    if not path or not path.exists():
        return {}
    return {k: (v or "").strip() for k, v in dotenv_values(path).items()}


for _key in ("ASI_ONE_API_KEY", "AGENTVERSE_API_KEY", "GITHUB_TOKEN"):
    if not os.getenv(_key, "").strip():
        for _n in AGENT_DIRS:
            _val = _agent_env(_n).get(_key, "")
            if _val:
                os.environ[_key] = _val
                break

AGENT_MODE = os.getenv("AGENT_MODE", "local").strip().lower()
JOBSTORE_URL = os.getenv("JOBSTORE_URL", "http://localhost:8000").rstrip("/")
AUDIO_DIR = Path(os.getenv("AUDIO_DIR", ROOT / "audio"))

PORTS = {"scraper": 8001, "pitch": 8002, "verifier": 8003, "tts": 8004}
for _name in PORTS:
    PORTS[_name] = int(os.getenv(f"{_name.upper()}_PORT", PORTS[_name]))

# Agentverse profile for each pipeline agent (mailbox mode). Handles are
# unique across Agentverse; override with SCRAPER_HANDLE etc. in .env.
PROFILES = {
    "scraper": ("Present Scraper", "present-scraper",
                "Turns project links (GitHub repo, demo site) into a structured brief with a "
                "source URL for every field."),
    "pitch": ("Present Pitch Writer", "present-pitch",
              "Writes a short pitch script from a project brief, one checkable claim per "
              "sentence, and rewrites claims that fail fact-checking."),
    "verifier": ("Present Pitch Verifier", "present-verifier",
                 "Checks every claim in a pitch against the project's sources and returns a "
                 "verdict with the exact quote that backs it."),
    "tts": ("Present Voice", "present-voice",
            "Turns a verified pitch script into audio."),
}


def seed_for(name: str) -> str:
    """agents/<name>/.env AGENT_SEED_PHRASE first, then <NAME>_SEED in the root .env.

    Using the template's seed means the pipeline agent has the same address as
    Coby's chat agent for that role, so run only one of the two at a time.
    """
    seed = _agent_env(name).get("AGENT_SEED_PHRASE") or os.getenv(f"{name.upper()}_SEED", "")
    seed = seed.strip()
    if seed:
        return seed
    if AGENT_MODE == "mailbox":
        raise RuntimeError(f"Set {name.upper()}_SEED in .env before running in mailbox mode.")
    # Dev-only default: fine on localhost, never use it on Agentverse.
    return f"present-local-dev-{name}-seed-do-not-use-on-agentverse"


def check_unique_seeds(names=("scraper", "pitch", "verifier", "tts")) -> None:
    """Two agents with the same seed get the same address and steal each other's messages."""
    seen: dict[str, str] = {}
    for n in names:
        try:
            seed = seed_for(n)
        except RuntimeError:
            continue
        if seed in seen:
            raise RuntimeError(f"{seen[seed]} and {n} use the same seed; each agent needs its own.")
        seen[seed] = n


def address_for(name: str) -> str:
    from uagents_core.identity import Identity

    return Identity.from_seed(seed_for(name), 0).address


# Handles of Coby's template agents; used when we run under his seed, so the
# Agentverse profile keeps the @handle the team already knows.
TEMPLATE_HANDLES = {"scraper": "winterhack-scraper", "pitch": "coby-pitch", "verifier": "coby-verifier"}


def handle_for(name: str) -> str:
    default = PROFILES[name][1]
    if _agent_env(name).get("AGENT_SEED_PHRASE") and name in TEMPLATE_HANDLES:
        default = TEMPLATE_HANDLES[name]
    return os.getenv(f"{name.upper()}_HANDLE", default).strip().lstrip("@")


def local_peers() -> dict[str, str]:
    """LOCAL_PEERS="agent1q...=http://127.0.0.1:9001/submit,..." for test doubles of
    bought agents running on this machine (used by the smoke test)."""
    out = {}
    for item in os.getenv("LOCAL_PEERS", "").split(","):
        if "=" in item:
            addr, url = item.split("=", 1)
            out[addr.strip()] = url.strip()
    return out


def scraper_rest_url() -> str:
    """Where the job store sends JobRequest. SCRAPER_URL overrides it."""
    return os.getenv("SCRAPER_URL", f"http://127.0.0.1:{PORTS['scraper']}/job")


def _local_resolver():
    """Our own agents by localhost rule; anything else through the Almanac."""
    from uagents.resolver import GlobalResolver, Resolver

    rules = {}
    for n, p in PORTS.items():
        try:
            rules[address_for(n)] = f"http://127.0.0.1:{p}/submit"
        except RuntimeError:  # seed not set yet (mailbox mode): resolve via Almanac
            pass
    rules.update(local_peers())

    class _Resolver(Resolver):
        async def resolve(self, destination: str):
            if destination in rules:
                return destination, [rules[destination]]
            return await GlobalResolver().resolve(destination)

    return _Resolver()


def make_agent(name: str):
    """Create a uAgent for one pipeline step, wired for the current mode."""
    from uagents import Agent
    from uagents_core.registration import AgentRegistrationPolicy

    check_unique_seeds()
    port = PORTS[name]
    title, _, description = PROFILES[name]
    readme = ROOT / "docs" / "agents" / f"{name}.md"

    if AGENT_MODE == "mailbox":
        if not os.getenv(f"{name.upper()}_HANDLE") and not _agent_env(name).get(
                "AGENT_SEED_PHRASE"):
            print(f"[{name}] warning: {name.upper()}_HANDLE not set, publishing as "
                  f"@{handle_for(name)}. Set it to keep an existing handle (see the handle in agents/{name}/agent.py).",
                  flush=True)
        agent = Agent(
            name=title, seed=seed_for(name), port=port, mailbox=True,
            handle=handle_for(name), description=description,
            readme_path=str(readme) if readme.exists() else None,
            resolve=_local_resolver(), handle_messages_concurrently=True,
        )

        @agent.on_event("startup")
        async def _connect(ctx):
            if not os.getenv("AGENTVERSE_API_KEY"):
                ctx.logger.warning("AGENTVERSE_API_KEY not set: open the inspector link "
                                   "above and click Connect -> Mailbox.")
                return
            from fetch_hackkit.register import connect_mailbox

            result = await connect_mailbox(agent)
            log = ctx.logger.info if result.ok else ctx.logger.error
            log(f"Agentverse: {'connected' if result.ok else 'FAILED'} "
                f"{result.profile_url} {result.detail}")

        return agent

    class _NoRegistration(AgentRegistrationPolicy):
        async def register(self, *args, **kwargs):
            return None

    return Agent(
        name=title,
        seed=seed_for(name),
        port=port,
        endpoint=[f"http://127.0.0.1:{port}/submit"],
        resolve=_local_resolver(),
        registration_policy=_NoRegistration(),
        publish_agent_details=False,
        enable_agent_inspector=False,
        report_events=False,
        handle_messages_concurrently=True,
    )
