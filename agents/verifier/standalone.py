"""Standalone mode (VERIFIER_SPEC §14): verify given claims against given links.

The claims are taken as already atomic, so Layer 1 (the LLM extraction) is
skipped: code types each claim instead (numeric if it has a number, tech if it
names a known technology, else feature). Then Layers 2-4 run as in the pipeline.
Links are fetched and chunked with the scraper's own functions (shared.sources).
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable

from .checks import numbers_in
from .deps import entity_in_text
from .models import Chunk, Claim, ClaimType, JsonLLM
from .retrieve import Embed
from .verify import verify_claims

MAX_CLAIMS = 20
MAX_URLS = 3

FetchSources = Callable[[list[str]], Awaitable[tuple[list[Chunk], list[str]]]]


def as_claims(texts: list[str]) -> list[Claim]:
    """Typed claims for texts that are already atomic (no LLM call)."""
    claims = []
    for i, text in enumerate((t.strip() for t in texts if t.strip()), start=1):
        entity = entity_in_text(text)
        kind: ClaimType = (
            "numeric"
            if numbers_in(text) or re.search(r"\d", text)
            else ("tech" if entity else "feature")
        )
        claims.append(
            Claim(claim_id=f"q{i}", sentence_id=f"q{i}", text=text, type=kind,
                  entity=entity if kind == "tech" else None)
        )  # fmt: skip
        if len(claims) == MAX_CLAIMS:
            break
    return claims


async def fetch_sources(urls: list[str]) -> tuple[list[Chunk], list[str]]:
    """Fetch and chunk links with the scraper's functions. Returns (chunks, unreadable urls)."""
    import httpx
    from shared.sources import chunk, fetch_url

    rows: list[dict] = []
    skipped: list[str] = []
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": "present-pitch-bot"}) as c:
        for url in urls:
            try:
                for src, body in await fetch_url(c, url):
                    rows.extend(chunk(src, body, len(rows)))
            except Exception:  # noqa: BLE001 - an unreadable link is reported, not fatal
                skipped.append(url)
    return [Chunk.model_validate(r) for r in rows], skipped


async def verify_request(
    claims: list[str],
    urls: list[str],
    llm: JsonLLM,
    fetch: FetchSources = fetch_sources,
    embed: Embed | None = None,
) -> tuple[list[dict], str | None]:
    """[{claim, verdict, quote, url}] for each claim, and an error message if nothing ran."""
    typed = as_claims(claims)
    if not typed:
        return [], "no claims given"
    chunks, skipped = await fetch(urls[:MAX_URLS])
    if not chunks:
        return [], f"couldn't read any of the links ({', '.join(skipped) or 'none given'})"
    verified = await verify_claims(typed, chunks, llm, embed=embed)
    return [
        {"claim": v.text, "verdict": v.verdict, "quote": v.quote, "url": v.url} for v in verified
    ], None
