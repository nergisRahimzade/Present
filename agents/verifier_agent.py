"""Verifier pipeline agent.

DraftReady v1 -> verify every sentence -> FixRequest (failed sentence ids) or Verified
DraftReady v2 -> verify only rewritten sentences -> Verified (no second fix)

With an ASI:One key, the five layers in agents/verifier/ do the work: each
sentence is split into atomic claims, and every claim row in the job store
carries its sentence_id, type, confidence and checks. Without a key, the
rule-based placeholder below runs instead (one claim per sentence), so the
keyless smoke test still passes.

Run from the repo root:  python -m agents.verifier_agent
Coby's ASI:One chat agent lives separately in agents/verifier/agent.py.
"""

from __future__ import annotations

import asyncio
import re

import httpx
from rapidfuzz import fuzz
from uagents import Context

from agents.verifier.models import Chunk, Sentence, VerifiedClaim
from agents.verifier.retrieve import default_embedder
from agents.verifier.score import (
    failed_sentence_ids,
    groundedness,
    merge_versions,
    rejected_quotes,
    sentences_to_verify,
)
from agents.verifier.verify import verify_sentences
from shared import jobstore, llm
from shared.bought import BoughtChat
from shared.chat_entry import BADGE, HELP_VERIFIER, verify_reply
from shared.config import make_agent
from shared.sources import chunk, fetch_url, find_urls
from shared.messages import DraftReady, FixRequest, Verified

agent = make_agent("verifier")
NAME = "verifier"


async def _verify_chat(ctx: Context, sender: str, text: str) -> str:
    """What marketplace buyers get: a claim + source links -> verdicts with quotes."""
    if llm.available():
        return await verify_chat_layers(text)
    return await verify_reply(text, verify_one)


async def verify_chat_layers(text: str) -> str:
    """The five layers on a chat message. The claim may be split into several claims."""
    urls = find_urls(text)[:3]
    claim = " ".join(re.sub(r"https?://\S+", " ", text).split())
    if not urls or len(claim) < 8:
        return HELP_VERIFIER
    chunks, skipped = [], []
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "present-pitch-bot"}) as c:
        for url in urls:
            try:
                for src, body in await fetch_url(c, url):
                    chunks.extend(chunk(src, body, len(chunks)))
            except Exception:  # noqa: BLE001 - report the link as unreadable
                skipped.append(url)
    if not chunks:
        return "I couldn't read any of those links, so I can't check the claim."

    embedder = await asyncio.to_thread(default_embedder)
    results = await verify_sentences(
        [Sentence(sentence_id="c1", text=claim)],
        [Chunk.model_validate(c) for c in chunks],
        _llm(),
        embedder,
    )
    urls_by_chunk = {c["chunk_id"]: c["url"] for c in chunks}
    out = [f"Checked against {len(urls) - len(skipped)} source(s), groundedness "
           f"{groundedness(results):.0%}:"]
    for r in results:
        out += ["", f"{BADGE.get(r.verdict, '?')} **{r.verdict.replace('_', ' ')}**: {r.text}"]
        if r.quote:
            out.append(f"> {r.quote}")
        if r.chunk_id in urls_by_chunk:
            out.append(f"Source: {urls_by_chunk[r.chunk_id]}")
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


_asi1 = None


def _llm():
    """One ASI:One client per process (fetch_hackkit's, for validated JSON output)."""
    global _asi1
    if _asi1 is None:
        from fetch_hackkit import ASI1

        _asi1 = ASI1()
    return _asi1


def _as_verified(row: dict) -> VerifiedClaim:
    return VerifiedClaim.model_validate(
        {**row, "quote": row.get("quote") or "", "reasoning": row.get("reasoning") or ""}
    )


def _latest_per_sentence(rows: list[dict], before: int) -> list[VerifiedClaim]:
    """Claims of earlier versions, keeping only each sentence's newest version."""
    rows = [r for r in rows if r["version"] < before and r.get("sentence_id")]
    newest: dict[str, int] = {}
    for r in rows:
        newest[r["sentence_id"]] = max(newest.get(r["sentence_id"], 0), r["version"])
    return [_as_verified(r) for r in rows if r["version"] == newest[r["sentence_id"]]]


async def verify_layers(job_id: str, version: int) -> tuple[list[str], float]:
    """The real verifier: five layers, incremental on version 2, results in the store."""
    await jobstore.status(job_id, "verifying")
    script = next(s for s in await jobstore.get(job_id, "scripts") if s["version"] == version)
    # In this pipeline each sentence's id is called claim_id (one per sentence).
    sentence_ids = [s["claim_id"] for s in script["sentences"]]
    todo = set(sentences_to_verify(sentence_ids, version, script.get("rewritten", [])))
    sentences = [
        Sentence(sentence_id=s["claim_id"], text=s["text"])
        for s in script["sentences"]
        if s["claim_id"] in todo
    ]
    chunks = [Chunk.model_validate(c) for c in await jobstore.get(job_id, "chunks")]
    previous = _latest_per_sentence(await jobstore.get(job_id, "claims"), before=version)
    await jobstore.event(job_id, NAME, f"Version {version}: checking {len(sentences)} sentence(s)")

    embedder = await asyncio.to_thread(default_embedder)  # loads once; blocking
    fresh = await verify_sentences(sentences, chunks, _llm(), embedder, version)
    await jobstore.put(job_id, "claims", [c.model_dump() for c in fresh])

    current = merge_versions(previous, fresh, sentence_ids)
    score, failed, rejected = groundedness(current), failed_sentence_ids(current), rejected_quotes(fresh)
    await jobstore.put(
        job_id,
        "reports",
        {"version": version, "score": score, "failed": failed, "rejected_quotes": rejected},
    )
    await jobstore.event(
        job_id,
        NAME,
        f"Version {version}: {len(fresh)} claims, groundedness {score:.0%}, "
        f"{len(failed)} sentence(s) to fix, {len(rejected)} quote(s) rejected",
    )
    return failed, score


async def verify(job_id: str, version: int) -> tuple[list[str], float]:
    if llm.available():
        return await verify_layers(job_id, version)
    return await verify_rule_based(job_id, version)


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
    try:
        failed, score = await verify(msg.job_id, msg.version)
        if failed and msg.version == 1:
            await jobstore.send_next(ctx, "pitch",
                           FixRequest(job_id=msg.job_id, failed_claim_ids=failed))
        else:
            await jobstore.send_next(ctx, "tts", Verified(job_id=msg.job_id, score=score))
    except Exception as exc:
        ctx.logger.exception("verify failed")
        await jobstore.fail(msg.job_id, NAME, exc)


if __name__ == "__main__":
    agent.run()
