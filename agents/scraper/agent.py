"""Scraper: fetches project links, chunks them, builds a sourced brief."""

from __future__ import annotations

from fetch_hackkit import ASI1Error, HackAgent, cards
from brief import fetch_github_repo, fetch_webpage, chunk_text, build_brief
import re

agent = HackAgent(
    name="Winterhack Scraper",
    handle="winterhack-scraper",
    description="Winterhack team agent. Pastes in 2-3 project links (repo, demo, docs) and returns a structured, sourced brief.",
    readme_path="README.md",
)

URL_RE = re.compile(r"https?://\S+")

# --- Chat entry point (ASI:One users) ---
@agent.on_text
async def on_text(ctx, msg):
    urls = URL_RE.findall(msg.text)
    if not urls:
        return "Paste 2-3 project links (GitHub repo, live demo, optional docs) and I'll build a sourced brief."
    try:
        brief, chunks, failed = await build_brief(urls)
    except ASI1Error:
        return "Add ASI_ONE_API_KEY to .env so I can build the brief."
    if brief is None:
        return f"Couldn't read any of those links: {', '.join(failed)}"
    warn = f"\n(couldn't read: {', '.join(failed)})" if failed else ""
    return (
        f"**Problem:** {brief.problem.value}\n\n"
        f"**Solution:** {brief.solution.value}\n\n"
        f"**Features:** {', '.join(f.value for f in brief.features)}\n\n"
        f"**Tech stack:** {', '.join(t.value for t in brief.tech_stack)}\n\n"
        f"Built from {len(urls) - len(failed)}/{len(urls)} links.{warn}"
    )

# --- Pipeline entry point (job store → scraper → Pitch) ---
# TODO: once messages.py exists, add:
# @agent.on_rest_post("/jobs", JobRequest, BriefReady)
# async def on_job_request(ctx, req: JobRequest) -> BriefReady:
#     brief, chunks, failed = await build_brief(req.urls)
#     # write brief + chunks to job store by req.job_id, POST events for failures
#     return BriefReady(job_id=req.job_id)

if __name__ == "__main__":
    agent.run()