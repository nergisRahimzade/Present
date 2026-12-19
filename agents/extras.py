"""Q&A prep (Mock Judge) and a slide deck (Santa's Slides), both bought agents.

The Verifier runs run_extras() once the script is verified, then marks the job done. Saved outputs (the website's panels read them):

    judge_questions  JSON list of 5 strings    or  judge_error
    slides_url       link to the .pptx         or  slides_outline (text)  or  slides_error

The errors hold only the reason ("timed out"): the website adds "Slides unavailable:".
"""

from __future__ import annotations

import asyncio
import json
import re

from shared import jobstore
from shared.bought import BoughtError

NAME = "verifier"  # the step these calls belong to in the live view
TIMEOUT_SEC = 60


def _value(brief: dict, *keys: str) -> str:
    for k in keys:
        v = (brief.get(k) or {}).get("value")
        if v:
            return " ".join(str(v).split())
    return ""


def judge_prompt(brief: dict) -> str:
    """Plain text only: Mock Judge can't open links."""
    title = _value(brief, "title", "name")
    summary = _value(brief, "abstract", "summary", "problem")
    summary = " ".join(re.split(r"(?<=[.!?])\s+", summary)[:3])
    text = re.sub(r"https?://\S+", "", f"{title}. {summary}")
    return f"all five: {' '.join(text.split())}"


def parse_questions(text: str) -> list[str]:
    """The 5 questions numbered 1. to 5.; [] if they aren't all there."""
    found: dict[int, str] = {}
    parts = re.split(r"(?m)^[ \t>*_#]*([1-5])[.)][ \t*_]*", text)
    for number, body in zip(parts[1::2], parts[2::2]):
        # a question ends at a blank line; what follows is a comment or a sign-off
        body = re.split(r"\n\s*\n", body.strip())[0]
        question = " ".join(body.replace("**", "").split()).strip("*_ ")
        if question:
            found.setdefault(int(number), question)
    return [found[n] for n in range(1, 6)] if len(found) == 5 else []


def pptx_link(uris: list[str]) -> str | None:
    return next((u for u in uris if re.search(r"\.pptx(?:$|[?#])", u, re.IGNORECASE)), None)


def _reason(ctx, name: str, exc: Exception) -> str:
    if isinstance(exc, BoughtError):  # already logged
        return str(exc)
    ctx.logger.exception(f"{name} failed")
    return "something went wrong"


async def _save(job_id: str, kind: str, value: str) -> None:
    await jobstore.put(job_id, "outputs", {"kind": kind, "value": value})


async def _judge(ctx, chat, job_id: str) -> None:
    questions, error = [], ""
    try:
        brief = await jobstore.get(job_id, "brief") or {}
        reply = await chat.ask_or_raise(ctx, "JUDGE", judge_prompt(brief), timeout=TIMEOUT_SEC)
        questions = parse_questions(reply.text)
        if not questions:
            error = "the reply didn't have five questions"
    except Exception as exc:
        error = _reason(ctx, "Mock Judge", exc)
    if questions:
        await _save(job_id, "judge_questions", json.dumps(questions))
        await jobstore.event(job_id, NAME, "Q&A questions from Mock Judge")
    else:
        await _save(job_id, "judge_error", error)
        await jobstore.event(job_id, NAME, f"Q&A prep unavailable: {error}", level="warning")


async def _slides(ctx, chat, job_id: str) -> None:
    kind, value = "slides_error", "the reply was empty"
    try:
        script = (await jobstore.get(job_id, "scripts"))[-1]
        text = " ".join(s["text"] for s in script["sentences"])
        reply = await chat.ask_or_raise(
            ctx, "SLIDES", f"{text} style: paper, slides: 6, for: researchers, no snow",
            timeout=TIMEOUT_SEC)
        # normally an attachment; some replies only write the link in the text
        link = pptx_link(reply.uris + re.findall(r"https?://[^\s<>()\"']+", reply.text))
        if link:
            kind, value = "slides_url", link
        elif reply.text.strip():
            kind, value = "slides_outline", reply.text.strip()
    except Exception as exc:
        value = _reason(ctx, "Santa's Slides", exc)
    await _save(job_id, kind, value)
    if kind == "slides_error":
        await jobstore.event(job_id, NAME, f"Slides unavailable: {value}", level="warning")
    else:
        what = "Slide deck" if kind == "slides_url" else "Slide outline"
        await jobstore.event(job_id, NAME, f"{what} from Santa's Slides")


async def run_extras(ctx, chat, job_id: str) -> None:
    """Ask both agents at once. Each saves its result or its error; neither stops the job."""
    results = await asyncio.gather(_judge(ctx, chat, job_id), _slides(ctx, chat, job_id),
                                   return_exceptions=True)
    for r in results:  # only if the job store refused a write
        if isinstance(r, Exception):
            ctx.logger.error(f"extras for {job_id}: {type(r).__name__}: {r}")
