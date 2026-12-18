"""Pitch pipeline agent (integration skeleton).

BriefReady  -> write script version 1 (one claim_id per sentence) -> DraftReady
FixRequest  -> rewrite only the failed sentences as version 2      -> DraftReady

Uses ASI:One when ASI_ONE_API_KEY is set, otherwise a rule-based stub so the
pipeline still runs end to end.

Run from the repo root:  python -m agents.pitch_agent
Coby's agents/pitch/agent.py does the same job plus ASI:One chat, under the same
seed: run one of the two. Voice and writer live in agents/pitch/pitchcraft.py.
"""

from __future__ import annotations

from uagents import Context

from agents.pitch import pitchcraft as pc
from shared import jobstore, llm
from shared import bought
from shared.bought import BoughtChat
from shared.chat_entry import pipeline_reply
from shared.config import make_agent
from shared.messages import BriefReady, DraftReady, FixRequest

agent = make_agent("pitch")
NAME = "pitch"
chat = BoughtChat(agent, on_user=pipeline_reply)
ANGLES = pc.ANGLES
MAX_SENTENCES = pc.MAX_SENTENCES


async def pick_angle(ctx: Context, job_id: str, brief: dict) -> str:
    """Add-on: ask the bought persona agent for an angle; default "technical"."""
    summary = (brief.get("summary") or {}).get("value", "")
    reply = await chat.ask(ctx, "PERSONA", (
        f"You are voting on the angle for a pitch to {brief.get('audience', 'judges')}. "
        f"Project: {summary[:500]}\nReply with exactly one word: {', '.join(ANGLES)}."),
        timeout=30)
    angle = "technical"
    if reply:
        angle = next((a for a in ANGLES if a in reply.text.lower()), "technical")
        await jobstore.event(job_id, NAME, f"Persona agent voted: {angle}")
    elif bought.address("PERSONA"):
        await jobstore.event(job_id, NAME, "Persona agent did not answer: angle 'technical'",
                             level="warning")
    await jobstore.put(job_id, "angle", {"angle": angle})
    return angle


def _why_failed(claims: list[dict]) -> dict:
    """One claim-like dict for a sentence the verifier may have split into several claims:
    the failed claims' verdicts and reasons, and the first chunk any of them quoted."""
    if len(claims) <= 1:
        return claims[0] if claims else {}
    failed = [c for c in claims if c.get("verdict") != "supported"] or claims
    return {
        "verdict": ", ".join(sorted({c.get("verdict") or "?" for c in failed})),
        "reasoning": "; ".join(f"{c['text']}: {c.get('reasoning') or c.get('verdict')}"
                               for c in failed),
        "chunk_id": next((c["chunk_id"] for c in failed if c.get("chunk_id")), None),
    }


async def write_draft(ctx: Context, job_id: str) -> None:
    await jobstore.status(job_id, "writing")
    brief = await jobstore.get(job_id, "brief")
    angle = await pick_angle(ctx, job_id, brief)
    chunks = await jobstore.get(job_id, "chunks")
    n = MAX_SENTENCES.get(brief.get("length_sec", 60), 8)
    tone = pc.resolve_tone(brief.get("tone"), brief.get("audience", "judges"))
    if llm.available():
        sentences = await pc.llm_script(brief, chunks, n, angle, tone)
    else:
        await jobstore.event(job_id, NAME, "No ASI_ONE_API_KEY: using the stub writer",
                             level="warning")
        sentences = pc.stub_script(brief, tone)[:n]
    if not sentences:
        raise RuntimeError("Pitch writer produced no sentences")
    script = [{"claim_id": f"c{i + 1}", "text": s} for i, s in enumerate(sentences)]
    await jobstore.put(job_id, "scripts", {"version": 1, "sentences": script, "tone": tone})
    await jobstore.event(job_id, NAME, f"Draft 1 written ({len(script)} sentences)")


async def write_fix(job_id: str, failed: list[str]) -> None:
    """Rewrite the sentences behind the failed claims (FixRequest.failed_claim_ids).

    The verifier sends atomic claim ids (v1-c2-c1); each claim row names its
    sentence_id. A bare sentence id (the keyless verifier) also works.
    """
    await jobstore.status(job_id, "fixing")
    scripts = await jobstore.get(job_id, "scripts")
    current = scripts[-1]
    tone = current.get("tone") or "informal"
    wanted = set(failed)
    by_sentence: dict[str, list[dict]] = {}
    for c in await jobstore.get(job_id, "claims"):
        if c["claim_id"] in wanted:
            by_sentence.setdefault(c.get("sentence_id") or c["claim_id"], []).append(c)
    targets = set(by_sentence) | wanted
    chunks_by_id = {c["chunk_id"]: c for c in await jobstore.get(job_id, "chunks")}
    new_sentences, rewritten = [], []
    for s in current["sentences"]:
        if s["claim_id"] in targets:
            claim = _why_failed(by_sentence.get(s["claim_id"], []))
            evidence = chunks_by_id.get(claim.get("chunk_id") or "", {}).get("text", "")
            text = await pc.rewrite(s["text"], claim, evidence, tone)
            rewritten.append(s["claim_id"])
            if text:
                new_sentences.append({"claim_id": s["claim_id"], "text": text})
        else:
            new_sentences.append(s)
    await jobstore.put(job_id, "scripts",
                       {"version": 2, "sentences": new_sentences, "rewritten": rewritten,
                        "tone": tone})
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


if __name__ == "__main__":
    agent.run()
