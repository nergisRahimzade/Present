"""Scraper + Cleaner pipeline agent (integration skeleton).

Receives JobRequest over REST from the job store, fetches each URL (GitHub
repos via the REST API, other pages via trafilatura), chunks the text, builds
a brief with a source URL per field, then sends BriefReady to the Pitch agent.

Run from the repo root:  python -m agents.scraper_agent
Coby's ASI:One chat agent lives separately in agents/scraper/agent.py.
"""

from __future__ import annotations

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


def build_brief(sources: list[tuple[str, str]]) -> dict:
    """Rule-based brief; each field keeps the URL it came from."""
    brief = {"name": None, "summary": None, "features": [], "tech": []}
    for url, text in sources:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if text.startswith("[") and "]" in lines[0]:  # dependency file
            for ln in lines[1:]:
                m = re.match(r'^"?([A-Za-z0-9_.\-@/]+)"?\s*[:=<>~!\[]?', ln)
                if m and m.group(1) not in {"{", "}", "[project]", "dependencies"}:
                    brief["tech"].append({"value": m.group(1), "source": url})
            continue
        for ln in lines:
            if ln.startswith("#") and not brief["name"]:
                brief["name"] = {"value": ln.lstrip("# ").strip(), "source": url}
            elif re.match(r"^[-*]\s+", ln):
                brief["features"].append({"value": re.sub(r"^[-*]\s+", "", ln), "source": url})
            elif not brief["summary"] and len(ln) > 40 and not ln.startswith(("!", "<", "[")):
                brief["summary"] = {"value": ln, "source": url}
    brief["features"] = brief["features"][:8]
    brief["tech"] = brief["tech"][:15]
    return brief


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
    brief = build_brief(sources)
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
