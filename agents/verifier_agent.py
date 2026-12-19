"""Verifier pipeline agent (uAgents wiring only; the logic is in agents/verifier/).

DraftReady v1 -> verify every sentence -> FixRequest(failed claim ids) or finish_job
DraftReady v2 -> verify only sentences whose text changed -> finish_job (never a 2nd fix)
finish_job asks the two bought agents (agents/extras.py), then marks the job done.
DraftReady v1 also starts the paper check (paper_check): up to 8 of the paper's own key
claims, checked against the other links only -> outputs paper_claims, paper_score or
paper_check_note. It never fails the job.

With an LLM key, agents/verifier/pipeline.py runs the five layers (see
docs/VERIFIER_AUDIT.md and VERIFIER_SPEC). Without a key, the rule-based
placeholder below runs instead (one claim per sentence), so the keyless smoke
test still passes.

Run from the repo root:  python -m agents.verifier_agent
Coby's ASI:One chat template lives separately in agents/verifier/agent.py.
"""

from __future__ import annotations

import asyncio
import json
import re

from rapidfuzz import fuzz
from uagents import Context

from agents.extras import run_extras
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
from shared.messages import DraftReady, FixRequest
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
NUM = re.compile(r"\d+(?:[.,]\d+)*")
JUDGE_VERDICTS = {"supported", "contradicted", "not_enough_info"}


def _numbers(text: str) -> set[float]:
    """Digits in a text as values, so "1,000" and "1000" or "28.4" and "28.40" match.
    Number words ("one", "two") are left out: "one of the best" is not a number claim."""
    out = set()
    for n in NUM.findall(text):
        try:
            out.add(float(n.replace(",", "")))
        except ValueError:  # "1.2.3" (a version) is not one number
            continue
    return out


def _fmt(numbers: set[float]) -> str:
    return ", ".join(f"{n:g}" for n in sorted(numbers))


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
    missing = _numbers(text) - _numbers(chunk["text"])
    if llm.available():
        j = await judge_llm(text, chunk["text"])
        q = (j.get("quote") or "").strip()
        verdict = j.get("verdict")
        verdict = verdict if verdict in JUDGE_VERDICTS else "not_enough_info"
        why = j.get("reasoning", "")
        if q and fuzz.partial_ratio(q, chunk["text"]) < 90:  # quote must really exist
            return {**result, "verdict": "unverifiable", "quote": q,
                    "reasoning": "Judge quote not found in source"}
        if verdict == "supported" and not q:  # a verdict with nothing to show for it
            return {**result, "verdict": "unverifiable", "quote": "",
                    "reasoning": "Judge said supported but quoted nothing from the source"}
        if verdict == "supported" and missing:  # the judge missed a wrong number
            return {**result, "verdict": "contradicted", "quote": q,
                    "reasoning": f"Numbers {_fmt(missing)} are not in the source. {why}".strip()}
        return {**result, "verdict": verdict, "quote": q, "reasoning": why}
    if cov >= 0.6 and missing:
        verdict, why = "contradicted", f"Numbers {_fmt(missing)} not in source"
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


# --- Paper check: the paper's own key claims, checked against the other links ---
PAPER_MAX_CLAIMS = 8
PAPER_CONCURRENCY = 4
PAPER_TEXT_CHARS = 12_000  # what the claim extractor reads; keeps the one LLM call fast
NO_SOURCES_NOTE = "Add a cited paper or dataset link to check the paper's claims"
_ARXIV_ID = re.compile(r"\d{4}\.\d{4,5}")
_FINDING = re.compile(r"\d|\b(we (show|find|propose|introduce|present)|outperform|achiev|"
                      r"improv|state[- ]of[- ]the[- ]art|reduc|increas)", re.I)
PAPER_PROMPT = (
    "Below is text from a research paper. List up to {n} key claims a reader would want "
    "checked against the paper's sources: main results, numbers, comparisons with other "
    "work, what the method or dataset is. Rules: one claim per item, one sentence each; "
    "make each claim stand alone (name the method or dataset, never 'we', 'it' or 'this "
    "paper'); keep every number exactly as written; skip background, related work and "
    "future work. Reply as JSON: {{\"claims\": [\"...\"]}}\n\nPAPER:\n{text}"
)


def _norm_url(url: str) -> str:
    url = re.sub(r"^https?://(www\.)?", "", (url or "").strip().lower()).rstrip("/")
    return url.removesuffix(".git")


def _belongs(chunk_url: str, url: str) -> bool:
    """Is this chunk from that link? GitHub chunks carry file URLs under the repo URL, and
    arXiv abs / html / pdf links of one paper share its id."""
    c, u = _norm_url(chunk_url), _norm_url(url)
    if not u:
        return False
    if c == u or c.startswith(u + "/"):
        return True
    a, b = _ARXIV_ID.search(c), _ARXIV_ID.search(u)
    return bool(a and b and a.group() == b.group() and "arxiv" in c and "arxiv" in u)


def split_paper(brief: dict, chunks: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    """(paper chunks, source links, source chunks). The paper is brief["paper_url"], else
    the first link; every other link is a source."""
    urls = [u for u in brief.get("urls") or [] if u]
    paper_url = brief.get("paper_url") or (urls[0] if urls else "")
    sources = [u for u in urls if not _belongs(u, paper_url)]
    paper = [c for c in chunks if _belongs(c.get("url", ""), paper_url)]
    other = [c for c in chunks if c not in paper and any(_belongs(c.get("url", ""), u)
                                                         for u in sources)]
    return paper, sources, other


def _paper_text(brief: dict, paper: list[dict]) -> str:
    """The abstract and results chunks if the Scraper marked them, else the paper from the
    start, cut to PAPER_TEXT_CHARS."""
    marked = {f.get("chunk_id") for k, f in brief.items()
              if k in ("abstract", "results") and isinstance(f, dict)}
    picked = [c for c in paper if c["chunk_id"] in marked] or paper
    return "\n\n".join(c["text"] for c in picked)[:PAPER_TEXT_CHARS]


def _clean_claims(raw) -> list[str]:
    items = raw.get("claims", []) if isinstance(raw, dict) else raw
    out: list[str] = []
    for item in items if isinstance(items, list) else []:
        text = item.get("claim") or item.get("text") if isinstance(item, dict) else item
        text = " ".join(str(text or "").split())
        if len(text) >= 12 and text.lower() not in {c.lower() for c in out}:
            out.append(text)
    return out[:PAPER_MAX_CLAIMS]


def claims_by_rule(text: str) -> list[str]:
    """Keyless fallback: the paper's sentences that state a finding or a number."""
    found = [s for s in _sentences(text) if 40 <= len(s) <= 300 and _FINDING.search(s)]
    return _clean_claims(found)


async def extract_paper_claims(job_id: str, text: str) -> list[str]:
    """One LLM call; on any LLM failure the keyless rule takes over, so the check still runs."""
    if llm.available():
        try:
            prompt = PAPER_PROMPT.format(n=PAPER_MAX_CLAIMS, text=text)
            return _clean_claims(await llm.chat_json([{"role": "user", "content": prompt}],
                                                     temperature=0))
        except Exception as exc:
            await jobstore.event(job_id, NAME, f"Paper claim extraction fell back to rules "
                                               f"({type(exc).__name__})", "warning")
    return claims_by_rule(text)


async def check_paper_claim(i: int, claim: str, sources: list[dict],
                            sem: asyncio.Semaphore) -> dict:
    """One claim against the source chunks. Any error becomes an unverifiable verdict."""
    url_of = {c["chunk_id"]: c.get("url") for c in sources}
    async with sem:
        try:
            r = await verify_one(f"paper-{i}", claim, 1, sources)
        except Exception as exc:
            return {"claim": claim, "verdict": "unverifiable", "quote": "", "source_url": None,
                    "reasoning": f"The check failed ({type(exc).__name__}); try again"}
    return {"claim": claim, "verdict": r["verdict"], "quote": r.get("quote") or "",
            "source_url": url_of.get(r.get("chunk_id")), "reasoning": r.get("reasoning", "")}


async def _paper_note(job_id: str, note: str) -> None:
    await jobstore.put(job_id, "outputs", {"kind": "paper_check_note", "value": note})
    await jobstore.event(job_id, NAME, f"Paper check skipped: {note}")


async def paper_check(job_id: str) -> None:
    """Pull up to 8 key claims from the paper, check each against the source links only,
    and save paper_claims (JSON list) and paper_score, or paper_check_note. Never raises:
    a paper check problem must not fail the job."""
    try:
        brief = await jobstore.get(job_id, "brief") or {}
        chunks = await jobstore.get(job_id, "chunks") or []
        paper, sources, source_chunks = split_paper(brief, chunks)
        if not sources:
            return await _paper_note(job_id, NO_SOURCES_NOTE)
        if not paper:
            return await _paper_note(job_id, "Couldn't read the paper, so its claims "
                                             "weren't checked")
        if not source_chunks:
            return await _paper_note(job_id, "Couldn't read the source links, so the paper's "
                                             "claims weren't checked")
        claims = await extract_paper_claims(job_id, _paper_text(brief, paper))
        if not claims:
            return await _paper_note(job_id, "Found no checkable claims in the paper")
        await jobstore.event(job_id, NAME, f"Checking {len(claims)} paper claims")
        sem = asyncio.Semaphore(PAPER_CONCURRENCY)
        results = await asyncio.gather(*(check_paper_claim(i, c, source_chunks, sem)
                                         for i, c in enumerate(claims, 1)))
        supported = sum(r["verdict"] == "supported" for r in results)
        # The store keeps outputs as text, so the list goes in as JSON (JSON.parse on the page).
        await jobstore.put(job_id, "outputs",
                           {"kind": "paper_claims", "value": json.dumps(results)})
        await jobstore.put(job_id, "outputs",
                           {"kind": "paper_score", "value": f"{supported / len(results):.3f}"})
        await jobstore.event(job_id, NAME, f"Paper check: {supported} of {len(results)} supported")
    except Exception as exc:  # store hiccup etc.: report it, keep the job going
        try:
            await jobstore.event(job_id, NAME, f"Paper check failed: {type(exc).__name__}: {exc}",
                                 "warning")
        except Exception:
            pass


_paper_checks: dict[str, asyncio.Task] = {}
PAPER_WAIT_SEC = 90
AUDIO_NOTE = "Audio not included"


async def finish_job(ctx: Context, job_id: str) -> None:
    """The last step: slides and Q&A prep, then done. Whatever the bought agents do, the job
    finishes. The website stops reading a done job, so the paper check gets to save first."""
    results = await asyncio.gather(
        run_extras(ctx, chat, job_id),
        jobstore.put(job_id, "outputs", {"kind": "audio_error", "value": AUDIO_NOTE}),
        return_exceptions=True)
    for r in results:
        if isinstance(r, Exception):
            ctx.logger.error(f"finishing {job_id}: {type(r).__name__}: {r}")
    if job_id in _paper_checks:
        await asyncio.wait({_paper_checks[job_id]}, timeout=PAPER_WAIT_SEC)
    await jobstore.status(job_id, "done")


@agent.on_message(model=DraftReady)
async def on_draft(ctx: Context, sender: str, msg: DraftReady):
    """Version 1 also runs the paper check, alongside (never in the way of) the script check."""
    if msg.version == 1 and msg.job_id not in _paper_checks:
        check = _paper_checks[msg.job_id] = asyncio.create_task(paper_check(msg.job_id))
        await asyncio.gather(check, verify_draft(ctx, msg))
    else:
        await verify_draft(ctx, msg)


async def verify_draft(ctx: Context, msg: DraftReady) -> None:
    async def send_fix(failed: list[str]) -> None:
        await jobstore.send_next(ctx, "pitch", FixRequest(job_id=msg.job_id, failed_claim_ids=failed))

    async def send_verified(score: float) -> None:
        await finish_job(ctx, msg.job_id)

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
