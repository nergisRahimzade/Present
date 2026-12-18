"""Verifier pipeline agent (integration skeleton).

DraftReady v1 -> verify every sentence -> FixRequest (failed ids) or Verified
DraftReady v2 -> verify only rewritten sentences -> Verified (no second fix)

`verify_claims` is a placeholder: word-overlap retrieval plus an optional
ASI:One judge with a quote check. Swap in the real layers from
agents/verifier/{extract,retrieve,judge,checks,score}.py as they land.

Run from the repo root:  python -m agents.verifier_agent
Coby's ASI:One chat agent lives separately in agents/verifier/agent.py.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz
from uagents import Context

from shared import jobstore, llm
from shared.bought import BoughtChat
from shared.chat_entry import verify_reply
from shared.config import address_for, make_agent
from shared.messages import DraftReady, FixRequest, Verified

agent = make_agent("verifier")
NAME = "verifier"


async def _verify_chat(ctx: Context, sender: str, text: str) -> str:
    return await verify_reply(text, verify_one)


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


async def verify(job_id: str, version: int) -> tuple[list[str], float]:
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
    try:
        failed, score = await verify(msg.job_id, msg.version)
        if failed and msg.version == 1:
            await ctx.send(address_for("pitch"),
                           FixRequest(job_id=msg.job_id, failed_claim_ids=failed))
        else:
            await ctx.send(address_for("tts"), Verified(job_id=msg.job_id, score=score))
    except Exception as exc:
        ctx.logger.exception("verify failed")
        await jobstore.fail(msg.job_id, NAME, exc)


if __name__ == "__main__":
    agent.run()
