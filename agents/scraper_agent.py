"""Scraper + Cleaner pipeline agent (integration skeleton).

Receives JobRequest over REST from the job store, fetches each URL (GitHub
repos via the REST API, other pages via trafilatura), chunks the text, builds
a brief with a source URL per field, then sends BriefReady to the Pitch agent.

Run from the repo root:  python -m agents.scraper_agent
Coby's ASI:One chat agent lives separately in agents/scraper/agent.py.
"""

from __future__ import annotations
from pydantic import BaseModel
from fetch_hackkit import ASI1, ASI1Error

import asyncio
import re

import httpx
from uagents import Context, Model

from shared import jobstore
from shared.bought import BoughtChat
from shared.chat_entry import pipeline_reply
from shared.config import make_agent
from shared.messages import BriefReady, JobRequest
from shared.sources import chunk, fetch_url

agent = make_agent("scraper")
NAME = "scraper"
chat = BoughtChat(agent, on_user=pipeline_reply)


class Ack(Model):
    ok: bool
    job_id: str


class BriefField(BaseModel):
    value: str
    chunk_id: str


class LLMBrief(BaseModel):
    name: BriefField
    summary: BriefField
    features: list[BriefField]
    tech: list[BriefField]


async def build_brief(chunks: list[dict]) -> dict:
    """LLM-based brief; each field keeps the URL it came from."""
    empty = {"name": None, "summary": None, "features": [], "tech": []}
    if not chunks:
        return empty

    url_by_id = {c["chunk_id"]: c["url"] for c in chunks}
    context = "\n\n".join(f"[{c['chunk_id']}] (from {c['url']})\n{c['text']}" for c in chunks)
    prompt = (
        "Read these chunks of a project's docs. Fill in a brief: the project's "
        "name, a one-sentence summary, up to 8 key features, and up to 15 tech "
        "stack items. For every field, pick the chunk_id that best supports it.\n\n"
        + context
    )
    try:
        result = await ASI1().structured(prompt, LLMBrief)
    except ASI1Error:
        return empty  # LLM unavailable — demo should still not crash

    def entry(f: BriefField) -> dict:
        return {"value": f.value, "source": url_by_id.get(f.chunk_id, "")}

    return {
        "name": entry(result.name),
        "summary": entry(result.summary),
        "features": [entry(f) for f in result.features[:8]],
        "tech": [entry(f) for f in result.tech[:15]],
    }


async def run_job(ctx: Context, req: JobRequest) -> None:
    job_id = req.job_id
    await jobstore.status(job_id, "scraping")
    sources: list[tuple[str, str]] = []
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "present-pitch-bot"}) as client:
        for url in req.urls:
            try:
                got = await fetch_url(client, url)
                sources.extend(got)
                await jobstore.event(job_id, NAME, f"Scraped {url} ({len(got)} source(s))")
            except Exception as exc:
                # Bought source agent (optional) may read pages we can't, e.g. JS-heavy demos.
                reply = await chat.ask(ctx, "SOURCE",
                                       f"Read {url} and reply with the page's main text only.")
                if reply and len(reply.text) > 100:
                    sources.append((url, reply.text))
                    await jobstore.event(job_id, NAME, f"Read {url} via the bought source agent")
                else:
                    reason = str(exc).splitlines()[0]
                    await jobstore.event(job_id, NAME, f"Skipped {url}: {reason}",
                                         level="warning")
    if not sources:
        raise RuntimeError("None of the links could be scraped")
    chunks: list[dict] = []
    for url, text in sources:
        chunks.extend(chunk(url, text, len(chunks)))
    await jobstore.put(job_id, "chunks", chunks)
    brief = await build_brief(chunks)
    brief.update({"length_sec": req.length_sec, "audience": req.audience, "urls": req.urls,
                  "tone": req.tone})
    await jobstore.put(job_id, "brief", brief)
    await jobstore.event(job_id, NAME, f"Brief ready from {len(chunks)} chunks")


_tasks: set[asyncio.Task] = set()


async def _process(ctx: Context, req: JobRequest) -> None:
    try:
        await run_job(ctx, req)
        await jobstore.send_next(ctx, "pitch", BriefReady(job_id=req.job_id))
    except Exception as exc:
        ctx.logger.exception("scrape failed")
        await jobstore.fail(req.job_id, NAME, exc)


@agent.on_rest_post("/job", JobRequest, Ack)
async def on_job(ctx: Context, req: JobRequest) -> Ack:
    """Answer the job store at once; scrape in the background."""
    task = asyncio.create_task(_process(ctx, req))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return Ack(ok=True, job_id=req.job_id)


if __name__ == "__main__":
    agent.run()
