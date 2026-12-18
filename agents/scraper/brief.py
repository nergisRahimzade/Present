"""Turns 2-3 project links into chunks + a structured brief."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass

import httpx
import trafilatura
from pydantic import BaseModel
from fetch_hackkit import ASI1

GITHUB_RE = re.compile(r"github\.com/([^/]+)/([^/]+)")
DEP_FILES = ["package.json", "requirements.txt", "pyproject.toml"]


@dataclass
class Chunk:
    chunk_id: str
    url: str
    text: str
    start_offset: int
    end_offset: int


async def fetch_github_repo(repo_url: str) -> str:
    """Pull README + dependency files from a GitHub repo as one text blob."""
    m = GITHUB_RE.search(repo_url)
    if not m:
        return ""
    owner, repo = m.group(1), m.group(2).rstrip("/")
    token = os.getenv("GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    parts = []
    async with httpx.AsyncClient(timeout=15, headers=headers) as client:
        r = await client.get(f"https://api.github.com/repos/{owner}/{repo}/readme",
                              headers={**headers, "Accept": "application/vnd.github.raw"})
        if r.status_code == 200:
            parts.append(f"[README]\n{r.text}")

        for fname in DEP_FILES:
            r = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/contents/{fname}",
                headers={**headers, "Accept": "application/vnd.github.raw"},
            )
            if r.status_code == 200:
                parts.append(f"[{fname}]\n{r.text}")

    return "\n\n".join(parts)


async def fetch_webpage(url: str) -> str:
    """Pull clean article text from any page."""
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
        r = await client.get(url)
        r.raise_for_status()
    text = trafilatura.extract(r.text) or ""
    return text


def chunk_text(url: str, text: str, size: int = 800) -> list[Chunk]:
    """Split text into fixed-size chunks, each tagged with its source and offsets."""
    chunks = []
    for start in range(0, len(text), size):
        piece = text[start:start + size]
        if not piece.strip():
            continue
        # Stable across interpreters, with distinct IDs when the evidence changes.
        identity = f"{url}\0{start}\0{piece}".encode("utf-8")
        chunks.append(Chunk(
            chunk_id=hashlib.sha256(identity).hexdigest()[:24],
            url=url,
            text=piece,
            start_offset=start,
            end_offset=start + len(piece),
        ))
    return chunks


class BriefField(BaseModel):
    value: str
    chunk_id: str


class Brief(BaseModel):
    problem: BriefField
    solution: BriefField
    features: list[BriefField]
    tech_stack: list[BriefField]
    metrics: list[BriefField]


async def build_brief(urls: list[str]) -> tuple[Brief | None, list[Chunk], list[str]]:
    """Fetch every URL, chunk it, then ask the LLM to fill in the brief with chunk_ids."""
    all_chunks: list[Chunk] = []
    failed: list[str] = []

    for url in urls:
        try:
            text = await fetch_github_repo(url) if "github.com" in url else await fetch_webpage(url)
            if not text.strip():
                failed.append(url)
                continue
            all_chunks.extend(chunk_text(url, text))
        except Exception:
            failed.append(url)

    if not all_chunks:
        return None, [], failed

    context = "\n\n".join(f"[{c.chunk_id}] (from {c.url})\n{c.text}" for c in all_chunks)
    prompt = (
        "Read these chunks of a project's docs. Fill in a brief. "
        "For every field, pick the chunk_id that best supports it.\n\n" + context
    )

    llm = ASI1()
    brief = await llm.structured(prompt, Brief)
    return brief, all_chunks, failed