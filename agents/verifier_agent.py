"""Verifier pipeline agent (uAgents wiring only; the logic is in agents/verifier/).

DraftReady v1 -> verify every sentence -> FixRequest(failed claim ids) or Verified
DraftReady v2 -> verify only sentences whose text changed -> Verified (never a 2nd fix)

With an LLM key, agents/verifier/pipeline.py runs the five layers (see
docs/VERIFIER_AUDIT.md and VERIFIER_SPEC). Without a key, the rule-based
placeholder below runs instead (one claim per sentence), so the keyless smoke
test still passes.

Run from the repo root:  python -m agents.verifier_agent
Coby's ASI:One chat template lives separately in agents/verifier/agent.py.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz
from uagents import Context

from agents.verifier import llm as verifier_llm
from agents.verifier import pipeline
from agents.verifier.models import Sentence
from agents.verifier.standalone import fetch_sources, verify_request
from agents.verifier.standalone_messages import ClaimResult, VerifyRequest, VerifyResponse
from agents.verifier.score import groundedness
from agents.verifier.store import JobStore, fetch_dependency_files
from agents.verifier.verify import verify_sentences
from shared import jobstore, llm
from shared.bought import BoughtChat
from shared.chat_entry import BADGE, HELP_VERIFIER, verify_reply
from shared.config import make_agent
from shared.messages import DraftReady, FixRequest, Verified
from shared.sources import find_urls

agent = make_agent("verifier")
NAME = "verifier"


async def _verify_chat(ctx: Context, sender: str, text: str) -> str:
    """What marketplace buyers get: a claim + source links -> verdicts with quotes."""
    if verifier_llm.available():
        return await verify_chat_layers(text)
    return await verify_reply(text, verify_one)


async def verify_chat_layers(text: str) -> str:
    """The five layers on a chat message. The claim may be split into several claims."""
    urls = find_urls(text)[:3]
    claim = " ".join(re.sub(r"https?://\S+", " ", text).split())
    if not urls or len(claim) < 8:
        return HELP_VERIFIER
    chunks, skipped = await fetch_sources(urls)
    if not chunks:
        return "I couldn't read any of those links, so I can't check the claim."

    results = await verify_sentences(
        [Sentence(sentence_id="c1", text=claim)],
        chunks,
        verifier_llm.default_client(),
        embed=verifier_llm.embed,
    )
    out = [f"Checked against {len(urls) - len(skipped)} source(s), groundedness "
           f"{groundedness(results):.0%}:"]
    for r in results:
        out += ["", f"{BADGE.get(r.verdict, '?')} **{r.verdict.replace('_', ' ')}**: {r.text}"]
        if r.quote:
            out.append(f"> {r.quote}")
        if r.url:
            out.append(f"Source: {r.url}")
        out.append(f"Why: {r.reasoning} (confidence {r.confidence:.0%})")
    if skipped:
        out += ["", f"(Couldn't read: {', '.join(skipped)})"]
    return "\n".join(out)


chat = BoughtChat(agent, on_user=_verify_chat)
STOP = set("""a an and are as at be by for from has have in is it its of on or our that the
this to was we with will can your you they their these those which who what how offers built
project tool kind most""".split())
NUM = re.compile(r"\d+(?:[.,]\d+)?")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9_\-.]+", text.lower())
            if w not in STOP and len(w) > 2}


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def retrieve(claim: str, chunks: list[dict]) -> tuple[dict | None, float, str]:
    """Best chunk by word coverage; quote = its best-matching sentence."""
    words = _words(claim)
    best, best_cov = None, 0.0
    for c in chunks:
        cw = _words(c["text"])
        cov = len(words & cw) / max(len(words), 1)
        if cov > best_cov:
            best, best_cov = c, cov
    if not best:
        return None, 0.0, ""
    quote = max(_sentences(best["text"]), key=lambda s: fuzz.token_set_ratio(claim, s))
    return best, best_cov, quote


async def judge_llm(claim: str, evidence: str) -> dict:
    prompt = (
        "Does the evidence support the claim? Copy the quote exactly from the evidence. "
        'Reply as JSON: {"verdict": "supported|contradicted|not_enough_info", '
        '"quote": "...", "reasoning": "..."}\n\n'
        f"CLAIM: {claim}\nEVIDENCE: {evidence[:3000]}"
    )
    return await llm.chat_json([{"role": "user", "content": prompt}])


async def verify_one(claim_id: str, text: str, version: int, chunks: list[dict]) -> dict:
    chunk, cov, quote = retrieve(text, chunks)
    result = {"claim_id": claim_id, "version": version, "text": text,
              "chunk_id": chunk["chunk_id"] if chunk else None}
    if not chunk:
        return {**result, "verdict": "not_enough_info", "quote": None,
                "reasoning": "No source text mentions this"}
    if llm.available():
        j = await judge_llm(text, chunk["text"])
        q = (j.get("quote") or "").strip()
        if q and fuzz.partial_ratio(q, chunk["text"]) < 90:  # quote must really exist
            return {**result, "verdict": "unverifiable", "quote": q,
                    "reasoning": "Judge quote not found in source"}
        return {**result, "verdict": j.get("verdict", "not_enough_info"), "quote": q,
                "reasoning": j.get("reasoning", "")}
    nums_claim, nums_src = set(NUM.findall(text)), set(NUM.findall(chunk["text"]))
    if cov >= 0.6 and nums_claim - nums_src:
        verdict, why = "contradicted", f"Numbers {sorted(nums_claim - nums_src)} not in source"
    elif cov >= 0.6:
        verdict, why = "supported", f"{cov:.0%} of the claim's key words are in the source"
    else:
        verdict, why = "not_enough_info", f"Only {cov:.0%} of key words found in sources"
    return {**result, "verdict": verdict, "quote": quote, "reasoning": why}


async def verify_rule_based(job_id: str, version: int) -> tuple[list[str], float]:
    """Keyless placeholder: one claim per sentence, word-overlap verdicts."""
    await jobstore.status(job_id, "verifying")
    scripts = await jobstore.get(job_id, "scripts")
    script = next(s for s in scripts if s["version"] == version)
    chunks = await jobstore.get(job_id, "chunks")
    todo = script["sentences"]
    if version > 1:
        todo = [s for s in todo if s["claim_id"] in set(script.get("rewritten", []))]
    results = [await verify_one(s["claim_id"], s["text"], version, chunks) for s in todo]
    await jobstore.put(job_id, "claims", results)

    latest: dict[str, dict] = {}
    for c in await jobstore.get(job_id, "claims"):
        latest[c["claim_id"]] = c
    final_ids = [s["claim_id"] for s in script["sentences"]]
    verdicts = [latest[i]["verdict"] for i in final_ids if i in latest]
    score = sum(v == "supported" for v in verdicts) / max(len(verdicts), 1)
    failed = [i for i in final_ids if latest.get(i, {}).get("verdict") != "supported"]
    await jobstore.put(job_id, "reports", {"version": version, "score": score, "failed": failed})
    await jobstore.event(job_id, NAME,
                         f"Version {version}: groundedness {score:.0%}, {len(failed)} failed")
    return failed, score


@agent.on_message(model=DraftReady)
async def on_draft(ctx: Context, sender: str, msg: DraftReady):
    async def send_fix(failed: list[str]) -> None:
        await jobstore.send_next(ctx, "pitch", FixRequest(job_id=msg.job_id, failed_claim_ids=failed))

    async def send_verified(score: float) -> None:
        await jobstore.send_next(ctx, "tts", Verified(job_id=msg.job_id, score=score))

    try:
        if verifier_llm.available():
            outcome = await pipeline.handle_draft(
                JobStore(msg.job_id, NAME), msg.version, verifier_llm.default_client(),
                send_fix, send_verified, embed=verifier_llm.embed,
                fetch_deps=fetch_dependency_files,
            )
            if outcome.action == "duplicate":
                ctx.logger.info(f"duplicate DraftReady {msg.job_id} v{msg.version} ignored")
            return
        if (msg.job_id, msg.version) in _seen:  # keyless path: same duplicate rule
            return
        _seen.add((msg.job_id, msg.version))
        failed, score = await verify_rule_based(msg.job_id, msg.version)
        if failed and msg.version == 1:
            await jobstore.status(msg.job_id, "fixing")
            await send_fix(failed)
        else:
            await jobstore.status(msg.job_id, "verified")
            await send_verified(score)
    except Exception as exc:  # store unreachable, script missing, next agent unreachable
        ctx.logger.exception("verify failed")
        await jobstore.fail(msg.job_id, NAME, exc)


_seen: set[tuple[str, int]] = set()


@agent.on_message(model=VerifyRequest, replies={VerifyResponse})
async def on_verify_request(ctx: Context, sender: str, msg: VerifyRequest):
    """Standalone mode (VERIFIER_SPEC §14): claims + links in, verdicts with quotes out."""
    if not verifier_llm.available():
        await ctx.send(sender, VerifyResponse(results=[], error="the verifier has no LLM key"))
        return
    try:
        results, error = await verify_request(
            msg.claims, msg.urls, verifier_llm.default_client(), embed=verifier_llm.embed
        )
    except Exception as exc:  # never leave the caller waiting
        ctx.logger.exception("standalone verify failed")
        results, error = [], f"{type(exc).__name__}: {exc}"
    await ctx.send(sender, VerifyResponse(results=[ClaimResult(**r) for r in results], error=error))


if __name__ == "__main__":
    agent.run()
