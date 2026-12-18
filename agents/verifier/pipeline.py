"""The DraftReady handler's logic (VERIFIER_SPEC §5), testable without uAgents.

handle_draft() takes the job store, the LLM, the embedder and two send
callbacks as arguments; agents/verifier_agent.py passes the real ones, tests
pass fakes (see tests/test_pipeline.py, the StudyBuddy end-to-end test).

1. Idempotency: a DraftReady for a version that is running or already has a
   report is ignored.
2. Status verifying; load the script and the chunks.
3. Version 1: verify every sentence. Version 2: compare each sentence with
   version 1; carry claims of unchanged sentences over, verify the others,
   drop claims of removed sentences.
4. Layers 1-4 on the sentences to verify, Layer 5 on the full claim set.
5. Write claims, the report and score_v{version}.
6. Version 1 with failed claims -> status fixing, FixRequest(failed claim ids).
   Otherwise -> status verified, Verified(score). Version 2 always ends here.
7. If verification itself raises, an error event is posted, the unfinished
   sentences get unverifiable claims, and Verified is still sent. (Failures to
   read the script or to write to the store, and failures to send, are raised:
   the agent then marks the job failed, which is visible too.)
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from .config import MAX_CLAIMS
from .deps import dependency_file
from .models import Chunk, JsonLLM, Sentence, VerifiedClaim, check
from .retrieve import Embed, forget_job
from .score import (
    carry_over,
    changed_sentences,
    failed_claim_ids,
    groundedness,
    in_script_order,
    next_step,
    rejected_quotes,
)
from .verify import verify_sentences

NAME = "verifier"


class Store(Protocol):
    job_id: str

    async def job(self) -> dict: ...
    async def brief(self) -> dict | None: ...
    async def script(self, version: int) -> dict | None: ...
    async def chunks(self) -> list[dict]: ...
    async def put_chunks(self, items: list[dict]) -> None: ...
    async def claims(self) -> list[dict]: ...
    async def put_claims(self, items: list[dict]) -> None: ...
    async def reports(self) -> list[dict]: ...
    async def put_report(self, report: dict) -> None: ...
    async def set_output(self, kind: str, value: object) -> None: ...
    async def set_status(self, status: str) -> None: ...
    async def event(self, message: str, level: str = "info") -> None: ...


FetchDeps = Callable[[list[str]], Awaitable[list[tuple[str, str]]]]


@dataclass
class Outcome:
    action: Literal["fix", "verified", "duplicate"]
    score: float | None = None
    failed_claim_ids: list[str] = field(default_factory=list)
    error: str | None = None


_in_flight: set[tuple[str, int]] = set()


def sentences_of(script: dict) -> list[Sentence]:
    """Script sentences; this pipeline names the sentence id `claim_id` (c1, c2...)."""
    return [
        Sentence(sentence_id=s.get("sentence_id") or s["claim_id"], text=s["text"])
        for s in script.get("sentences", [])
    ]


def project_name(brief: dict | None) -> str | None:
    name = (brief or {}).get("name")
    if isinstance(name, dict):
        name = name.get("value")
    return str(name) if name else None


def latest_claims(rows: Sequence[dict], before: int) -> list[VerifiedClaim]:
    """Verifier claims of earlier versions, each sentence's newest version only."""
    rows = [r for r in rows if r["version"] < before and r.get("sentence_id")]
    newest: dict[str, int] = {}
    for r in rows:
        newest[r["sentence_id"]] = max(newest.get(r["sentence_id"], 0), r["version"])
    out = []
    for r in rows:
        if r["version"] != newest[r["sentence_id"]]:
            continue
        row = {k: v for k, v in r.items() if v is not None}
        out.append(VerifiedClaim.model_validate({"confidence": 0.0, **row}))
    return out


def unverifiable_claims(
    sentences: Sequence[Sentence], version: int, why: str
) -> list[VerifiedClaim]:
    """One whole-sentence unverifiable claim per sentence the verifier couldn't finish."""
    return [
        VerifiedClaim(
            claim_id=f"v{version}-{s.sentence_id}-c1",
            version=version,
            sentence_id=s.sentence_id,
            text=s.text,
            type="numeric" if re.search(r"\d", s.text) else "feature",
            verdict="unverifiable",
            reasoning=why,
            confidence=0.0,
            checks=[check("verifier", "fail", why)],
        )
        for s in sentences
    ]


async def _dependency_chunks(
    store: Store, chunks: list[Chunk], rows: list[dict], fetch_deps: FetchDeps | None
) -> list[Chunk]:
    """If no dependency file was scraped, fetch them from the GitHub repo and store them
    as chunks (so their quotes pass the quote check). Problems are warnings only."""
    if fetch_deps is None or any(dependency_file(c) for c in chunks):
        return chunks
    try:
        urls = (await store.job()).get("urls") or []
        found = await fetch_deps(urls)
    except Exception as exc:  # noqa: BLE001 - optional source, never fatal
        await store.event(f"Couldn't fetch dependency files: {type(exc).__name__}", "warning")
        return chunks
    if not found:
        return chunks
    new = [{"chunk_id": f"dep{i}", "url": u, "text": t} for i, (u, t) in enumerate(found, 1)]
    await store.put_chunks([*rows, *new])
    await store.event(f"Added {len(new)} dependency file(s) from GitHub as sources")
    return [*chunks, *(Chunk.model_validate(n) for n in new)]


async def handle_draft(
    store: Store,
    version: int,
    llm: JsonLLM,
    send_fix: Callable[[list[str]], Awaitable[Any]],
    send_verified: Callable[[float], Awaitable[Any]],
    embed: Embed | None = None,
    fetch_deps: FetchDeps | None = None,
) -> Outcome:
    key = (store.job_id, version)
    if key in _in_flight or any(r.get("version") == version for r in await store.reports()):
        await store.event(f"Ignored a duplicate DraftReady for version {version}")
        return Outcome("duplicate")
    _in_flight.add(key)
    try:
        return await _run(store, version, llm, send_fix, send_verified, embed, fetch_deps)
    finally:
        _in_flight.discard(key)


async def _run(
    store: Store,
    version: int,
    llm: JsonLLM,
    send_fix: Callable[[list[str]], Awaitable[Any]],
    send_verified: Callable[[float], Awaitable[Any]],
    embed: Embed | None,
    fetch_deps: FetchDeps | None,
) -> Outcome:
    await store.set_status("verifying")
    await store.event(f"Verifying version {version}")

    # Inputs. Failing to read them raises: the agent marks the job failed.
    script = await store.script(version)
    if script is None:
        raise RuntimeError(f"no script version {version} in the job store")
    sentences = sentences_of(script)
    carried: list[VerifiedClaim] = []
    todo = sentences
    if version > 1:
        old = await store.script(version - 1)
        changed = changed_sentences(sentences, sentences_of(old) if old else [])
        previous = latest_claims(await store.claims(), before=version)
        carried = carry_over(previous, sentences, changed)
        todo = [s for s in sentences if s.sentence_id in set(changed)]
        await store.event(f"Re-verifying {len(todo)} rewritten sentence(s)")

    error: str | None = None
    try:
        rows = await store.chunks()
        chunks = [Chunk.model_validate(c) for c in rows]
        if version == 1:
            chunks = await _dependency_chunks(store, chunks, rows, fetch_deps)

        async def report(message: str, level: str) -> None:
            await store.event(message, level)

        fresh = await verify_sentences(
            todo,
            chunks,
            llm,
            version=version,
            embed=embed,
            job_id=store.job_id,
            project_name=project_name(await store.brief()),
            max_claims=MAX_CLAIMS - len(carried),
            report=report,
        )
    except Exception as exc:  # noqa: BLE001 - spec §5.8: finish the job, visibly
        error = f"{type(exc).__name__}: {exc}"
        await store.event(f"Verifier error: {error} — marked {len(todo)} sentence(s) "
                          "unverifiable", "error")  # fmt: skip
        fresh = unverifiable_claims(todo, version, f"Verifier error: {error}")
    if version > 1:
        forget_job(store.job_id)  # the job's last verification: free the cached embeddings

    current = in_script_order([*carried, *fresh], sentences)
    await store.put_claims([c.model_dump(mode="json") for c in fresh])

    score = groundedness(current)
    failed = failed_claim_ids(current)
    supported = sum(c.verdict == "supported" for c in current)
    if not current:
        await store.event("No checkable claims in the script: score 100%")
    else:
        await store.event(f"Score {score:.0%} ({supported}/{len(current)})")
    with_claims = {c.sentence_id for c in current}
    await store.put_report(
        {
            "version": version,
            "score": score,
            "failed": failed,
            "rejected_quotes": rejected_quotes(fresh),
            "no_claims": [s.sentence_id for s in sentences if s.sentence_id not in with_claims],
            "carried_over": len(carried),
            "error": error,
        }
    )
    await store.set_output(f"score_v{version}", score)

    if error is None and next_step(version, failed) == "fix":
        await store.set_status("fixing")
        await send_fix(failed)
        await store.event(f"Sent {len(failed)} claim(s) back to Pitch agent")
        return Outcome("fix", score, failed)

    if version == 1:
        await store.set_output("score_v2", score)  # no fix needed: v2 score = v1 score
    await store.set_status("verified")
    await send_verified(score)
    await store.event(f"Final score {score:.0%} — sent to TTS")
    return Outcome("verified", score, failed, error)
