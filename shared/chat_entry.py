"""What our agents answer when someone chats with them on ASI:One.

- Scraper and Pitch: paste project links -> run the whole pipeline through the
  job store and reply with the verified script, badges and score.
- Verifier (standalone, the one we sell): a claim plus source links -> verdict
  with the quote behind it.
"""

from __future__ import annotations

import asyncio
import re

import httpx

from shared.config import JOBSTORE_URL
from shared.sources import chunk, fetch_url, find_urls

BADGE = {"supported": "✓", "contradicted": "✗", "mismatch": "⚠", "not_enough_info": "?",
         "unverifiable": "—"}

HELP_PIPELINE = (
    "Paste 1-3 links to your project (GitHub repo, demo site, doc) and I'll write a "
    "pitch where every sentence is checked against those sources. Add \"investors\" "
    "or \"3 min\" to change the audience or length."
)
HELP_VERIFIER = (
    "Send a claim and the source links to check it against, e.g.\n"
    "\"Our app supports offline mode. https://github.com/you/app\"\n"
    "I'll reply with a verdict and the exact quote from the sources."
)


async def pipeline_reply(ctx, sender: str, text: str, tone: str | None = None) -> str:
    urls = find_urls(text)[:3]
    if not urls:
        return HELP_PIPELINE
    low = text.lower()
    body = {"urls": urls, "audience": "investors" if "investor" in low else "judges",
            "length_sec": 180 if re.search(r"\b3\s*-?\s*min", low) else 60}
    tone = tone or ("informal" if re.search(r"\b(informal|casual)\b", low)
                    else "formal" if re.search(r"\bformal\b", low) else None)
    if tone:
        body["tone"] = tone
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.post(f"{JOBSTORE_URL}/jobs", json=body)
        r.raise_for_status()
        job_id = r.json()["job_id"]
        for _ in range(240):
            job = (await client.get(f"{JOBSTORE_URL}/jobs/{job_id}")).json()
            if job["status"] in {"done", "failed"}:
                break
            await asyncio.sleep(1)
        else:
            return f"Still working on it (job {job_id}). Please ask again in a minute."
    if job["status"] == "failed":
        return f"Sorry, I couldn't finish this pitch: {job['error']}"
    verdict = {c["claim_id"]: c["verdict"] for c in job["claims"]}
    lines = [f"{BADGE.get(verdict.get(s['claim_id']), '?')} {s['text']}"
             for s in job["script"]["sentences"]]
    score = job["score_v2"] if job["score_v2"] is not None else job["score_v1"]
    voice = f", {tone} voice" if tone else ""
    out = [f"**Verified pitch** ({body['length_sec']} s, for {body['audience']}{voice}), "
           f"groundedness {score:.0%}", "", *lines]
    if job["score_v2"] is not None:
        out += ["", f"Before the fix pass: {job['score_v1']:.0%}"]
    audio = job.get("audio_url")
    if audio and audio.startswith("http") and "localhost" not in audio:
        out += ["", f"Audio: {audio}"]
    return "\n".join(out)


async def verify_reply(text: str, verify_one) -> str:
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
            except Exception:
                skipped.append(url)
    if not chunks:
        return "I couldn't read any of those links, so I can't check the claim."
    r = await verify_one("c1", claim, 1, chunks)
    src = next((c["url"] for c in chunks if c["chunk_id"] == r["chunk_id"]), None)
    out = [f"{BADGE.get(r['verdict'], '?')} **{r['verdict'].replace('_', ' ')}**: {claim}"]
    if r.get("quote"):
        out.append(f"> {r['quote']}")
    if src:
        out.append(f"Source: {src}")
    if r.get("reasoning"):
        out.append(f"Why: {r['reasoning']}")
    if skipped:
        out.append(f"(Couldn't read: {', '.join(skipped)})")
    return "\n".join(out)
