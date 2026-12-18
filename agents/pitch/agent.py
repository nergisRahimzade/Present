"""Pitch: writes spoken project pitches in a formal or informal voice.

Two ways in, one agent (the team's hybrid):
- Pipeline: BriefReady / FixRequest from shared/messages.py; data in the job store.
  Writes script v1 (one claim per sentence), and v2 after the verifier's fixes.
- ASI:One chat (@coby-pitch): paste project links for a verified pitch through the
  whole pipeline, or describe a project for a quick pitch. Say "formal" or
  "informal" (or tap the card) to switch voice; the choice sticks for the chat.

Run it:  uv run python agent.py   (port 8002, mailbox on Agentverse)
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))  # for `shared`

import httpx
from fetch_hackkit import HackAgent, cards
from shared import jobstore, llm
from shared.chat_entry import pipeline_reply
from shared.config import JOBSTORE_URL, _local_resolver
from shared.messages import BriefReady, DraftReady, FixRequest
from shared.sources import fetch_url, find_urls
from uagents import Context

import pitchcraft as pc

NAME = "pitch"

agent = HackAgent(
    name="Pitch",
    # Hardcoded: the template reads AGENT_HANDLE before .env is loaded.
    handle="coby-pitch",
    port=int(os.getenv("PITCH_PORT", "8002")),
    description=(
        "Writes a spoken 60-second or 3-minute pitch for your project from its links, "
        "in a formal (keynote) or informal (demo day) voice, with every claim fact-checked."
    ),
    readme_path=str(Path(__file__).with_name("README.md")),
    # Our pipeline peers live on localhost; everyone else resolves through Agentverse.
    resolve=_local_resolver(),
    # A chat that waits on the pipeline must not block the BriefReady it is waiting for.
    handle_messages_concurrently=True,
)

GREETINGS = {"hi", "hello", "hey", "menu", "start", "help", "?"}


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #


async def pick_angle(ctx: Context, job_id: str, brief: dict) -> str:
    """Ask the bought persona agent for an angle, if one is configured; else technical."""
    angle = "technical"
    persona = os.getenv("PERSONA_AGENT_ADDRESS", "").strip()
    if persona:
        from fetch_hackkit.peers import ask_agent

        summary = (brief.get("summary") or {}).get("value", "")
        try:
            reply = await ask_agent(
                ctx,
                persona,
                (
                    f"You are voting on the angle for a pitch to {brief.get('audience', 'judges')}. "
                    f"Project: {summary[:500]}\nReply with exactly one word: {', '.join(pc.ANGLES)}."
                ),
                timeout=30,
            )
            angle = next((a for a in pc.ANGLES if a in str(reply).lower()), "technical")
            await jobstore.event(job_id, NAME, f"Persona agent voted: {angle}")
        except Exception:  # noqa: BLE001  (any failure -> default angle)
            await jobstore.event(
                job_id, NAME, "Persona agent did not answer: angle 'technical'", level="warning"
            )
    await jobstore.put(job_id, "angle", {"angle": angle})
    return angle


async def write_draft(ctx: Context, job_id: str) -> None:
    await jobstore.status(job_id, "writing")
    brief = await jobstore.get(job_id, "brief")
    tone = pc.resolve_tone(brief.get("tone"), brief.get("audience", "judges"))
    angle = await pick_angle(ctx, job_id, brief)
    chunks = await jobstore.get(job_id, "chunks")
    n = pc.MAX_SENTENCES.get(brief.get("length_sec", 60), 8)
    if llm.available():
        sentences = await pc.llm_script(brief, chunks, n, angle, tone)
    else:
        await jobstore.event(
            job_id, NAME, "No ASI_ONE_API_KEY: using the stub writer", level="warning"
        )
        sentences = pc.stub_script(brief, tone)[:n]
    if not sentences:
        raise RuntimeError("Pitch writer produced no sentences")
    script = [{"claim_id": f"c{i + 1}", "text": s} for i, s in enumerate(sentences)]
    await jobstore.put(job_id, "scripts", {"version": 1, "sentences": script, "tone": tone})
    await jobstore.event(job_id, NAME, f"Draft 1 written, {tone} voice ({len(script)} sentences)")


async def write_fix(job_id: str, failed: list[str]) -> None:
    await jobstore.status(job_id, "fixing")
    current = (await jobstore.get(job_id, "scripts"))[-1]
    brief = await jobstore.get(job_id, "brief")
    tone = current.get("tone") or pc.resolve_tone(brief.get("tone"), brief.get("audience"))
    claims = {c["claim_id"]: c for c in await jobstore.get(job_id, "claims")}
    chunks_by_id = {c["chunk_id"]: c for c in await jobstore.get(job_id, "chunks")}
    new_sentences, rewritten = [], []
    for s in current["sentences"]:
        if s["claim_id"] in failed:
            claim = claims.get(s["claim_id"], {})
            evidence = chunks_by_id.get(claim.get("chunk_id") or "", {}).get("text", "")
            text = await pc.rewrite(s["text"], claim, evidence, tone)
            rewritten.append(s["claim_id"])
            if text:
                new_sentences.append({"claim_id": s["claim_id"], "text": text})
        else:
            new_sentences.append(s)
    await jobstore.put(
        job_id,
        "scripts",
        {"version": 2, "sentences": new_sentences, "rewritten": rewritten, "tone": tone},
    )
    await jobstore.event(job_id, NAME, f"Draft 2 rewrote {len(rewritten)} sentence(s)")


@agent.on_message(model=BriefReady)
async def on_brief(ctx: Context, sender: str, msg: BriefReady):
    try:
        await write_draft(ctx, msg.job_id)
        await jobstore.send_next(ctx, "verifier", DraftReady(job_id=msg.job_id, version=1))
    except Exception as exc:
        ctx.logger.exception("draft failed")
        await jobstore.fail(msg.job_id, NAME, exc)


@agent.on_message(model=FixRequest)
async def on_fix(ctx: Context, sender: str, msg: FixRequest):
    try:
        await write_fix(msg.job_id, msg.failed_claim_ids)
        await jobstore.send_next(ctx, "verifier", DraftReady(job_id=msg.job_id, version=2))
    except Exception as exc:
        ctx.logger.exception("fix failed")
        await jobstore.fail(msg.job_id, NAME, exc)


# --------------------------------------------------------------------------- #
# ASI:One chat
# --------------------------------------------------------------------------- #


def _key(session: str, what: str) -> str:
    return f"{what}:{session}"


def get_tone(ctx, session: str) -> str | None:
    return ctx.storage.get(_key(session, "tone"))


def set_tone(ctx, session: str, tone: str) -> None:
    ctx.storage.set(_key(session, "tone"), tone)


def mode_card(current: str | None) -> cards.Card:
    now = pc.VOICE[current]["label"] if current else "automatic (formal for investors)"
    return cards.carousel(
        "Pitch voice",
        [
            cards.item(
                "formal",
                "Formal",
                action="voice_formal",
                subtitle="Keynote: polished, no contractions, measured",
            ),
            cards.item(
                "informal",
                "Informal",
                action="voice_informal",
                subtitle="Demo day: warm, conversational, one good hook",
            ),
        ],
        narration=(
            f"I'm **Pitch**. Paste 1-3 links to your project (repo, demo, docs) and I'll "
            f"write a fact-checked pitch, or just describe it for a quick draft. "
            f'Voice: **{now}**. Say "formal" or "informal" any time to switch.'
        ),
    )


def remix_card(tone: str) -> cards.Card:
    other = "informal" if tone == "formal" else "formal"
    return cards.carousel(
        "Try another voice",
        [
            cards.item(
                other,
                f"Rewrite it {other}",
                action=f"remix_{other}",
                subtitle=pc.VOICE[other]["label"],
            )
        ],
        narration=f'Say "{other}" to hear the same pitch in the other voice.',
    )


def _options(text: str) -> tuple[str, int]:
    low = text.lower()
    audience = "investors" if "investor" in low else "judges"
    length = 180 if any(k in low for k in ("3 min", "3-min", "three min", "180")) else 60
    return audience, length


async def _store_up() -> bool:
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            return (await client.get(f"{JOBSTORE_URL}/health")).status_code == 200
    except Exception:  # noqa: BLE001
        return False


async def _material_from_links(urls: list[str]) -> str:
    parts = []
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "present-pitch-bot"}) as c:
        for url in urls:
            try:
                for src, body in await fetch_url(c, url):
                    parts.append(f"[{src}]\n{body[:4000]}")
            except Exception:  # noqa: BLE001, S112  (unreadable link: skip it)
                continue
    return "\n\n".join(parts)


async def make_pitch(ctx, session: str, text: str, tone: str):
    """Links -> full verified pipeline when the job store is up; otherwise a quick draft."""
    audience, length = _options(text)
    urls = find_urls(text)[:3]
    ctx.storage.set(_key(session, "last"), text)
    if urls and await _store_up():
        return [await pipeline_reply(ctx, "", text, tone=tone), remix_card(tone)]
    if not llm.available():
        return "Add ASI_ONE_API_KEY to .env so I can write pitches."
    material = await _material_from_links(urls) if urls else text
    if not material.strip():
        return "I couldn't read any of those links. Try another link, or describe the project."
    sentences = await pc.quick_pitch(material, tone, audience, length)
    if not sentences:
        return "I couldn't write a pitch from that. Tell me a bit more about the project?"
    head = (
        f"**{pc.VOICE[tone]['label']} pitch** ({length} s, for {audience}). "
        "Quick draft, not fact-checked."
    )
    return [head + "\n\n" + " ".join(sentences), remix_card(tone)]


@agent.on_text
async def on_text(ctx, msg):
    text = msg.text.strip()
    session = msg.session
    asked = pc.detect_tone(text)
    if asked:
        set_tone(ctx, session, asked)
    if text.lower() in GREETINGS:
        return mode_card(get_tone(ctx, session))

    has_material = bool(find_urls(text)) or len(text) >= 60
    if asked and not has_material:
        last = ctx.storage.get(_key(session, "last"))
        if last:  # "make it formal" -> rewrite the last pitch in that voice
            return await make_pitch(ctx, session, last, asked)
        return (
            f"Done: I'll pitch in the **{pc.VOICE[asked]['label']}** voice. "
            "Paste your project links or describe the project."
        )
    if not has_material:
        return mode_card(get_tone(ctx, session))
    audience, _ = _options(text)
    tone = asked or get_tone(ctx, session) or pc.resolve_tone(None, audience)
    return await make_pitch(ctx, session, text, tone)


async def _switch(ctx, msg, tone: str, remix: bool):
    set_tone(ctx, msg.session, tone)
    last = ctx.storage.get(_key(msg.session, "last"))
    if remix and last:
        return await make_pitch(ctx, msg.session, last, tone)
    return (
        f"Voice set to **{pc.VOICE[tone]['label']}**. "
        "Paste your project links or describe the project."
    )


@agent.on_action("voice_formal")
async def voice_formal(ctx, msg, sel):
    return await _switch(ctx, msg, "formal", remix=False)


@agent.on_action("voice_informal")
async def voice_informal(ctx, msg, sel):
    return await _switch(ctx, msg, "informal", remix=False)


@agent.on_action("remix_formal")
async def remix_formal(ctx, msg, sel):
    return await _switch(ctx, msg, "formal", remix=True)


@agent.on_action("remix_informal")
async def remix_informal(ctx, msg, sel):
    return await _switch(ctx, msg, "informal", remix=True)


def menu() -> cards.Card:
    return mode_card(None)


if __name__ == "__main__":
    agent.run()
