"""Fetching and chunking project sources (shared by the Scraper and the Verifier's chat mode)."""

from __future__ import annotations

import base64
import os
import re
from urllib.parse import urlparse

import httpx
import trafilatura

CHUNK_CHARS = 800
MAX_SOURCE_CHARS = 30_000  # per source, so one huge page can't crowd out the others
DEP_FILES = ["requirements.txt", "pyproject.toml", "package.json"]


def _gh_headers() -> dict:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    h = {"Accept": "application/vnd.github+json"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


async def fetch_github(client: httpx.AsyncClient, owner: str, repo: str) -> list[tuple[str, str]]:
    """Return [(source_url, text)] for README and dependency files."""
    out = []
    base = f"https://api.github.com/repos/{owner}/{repo}"
    meta = await client.get(base, headers=_gh_headers())
    meta.raise_for_status()
    desc = meta.json().get("description") or ""
    if desc:
        out.append((f"https://github.com/{owner}/{repo}", f"{repo}: {desc}"))
    readme = await client.get(f"{base}/readme", headers=_gh_headers())
    if readme.status_code == 200:
        text = base64.b64decode(readme.json()["content"]).decode("utf-8", "replace")
        out.append((readme.json().get("html_url", base), text))
    for name in DEP_FILES:
        r = await client.get(f"{base}/contents/{name}", headers=_gh_headers())
        if r.status_code == 200:
            text = base64.b64decode(r.json()["content"]).decode("utf-8", "replace")
            out.append((r.json().get("html_url", name), f"[{name}]\n{text}"))
    return out


async def fetch_page(client: httpx.AsyncClient, url: str) -> list[tuple[str, str]]:
    resp = await client.get(url, follow_redirects=True)
    resp.raise_for_status()
    text = trafilatura.extract(resp.text, include_comments=False) or ""
    if not text.strip():
        raise ValueError("no readable text (JS-only page?)")
    return [(url, text)]


def chunk(url: str, text: str, start_id: int) -> list[dict]:
    text = text[:MAX_SOURCE_CHARS]
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks, buf, offset, buf_start = [], "", 0, 0
    for p in paras:
        if buf and len(buf) + len(p) > CHUNK_CHARS:
            chunks.append((buf, buf_start))
            buf, buf_start = "", offset
        buf = f"{buf}\n\n{p}" if buf else p
        offset += len(p) + 2
    if buf:
        chunks.append((buf, buf_start))
    return [
        {"chunk_id": f"k{start_id + i}", "url": url, "text": t, "start_offset": s,
         "end_offset": s + len(t)}
        for i, (t, s) in enumerate(chunks)
    ]


def chunk_sources(sources: list[tuple[str, str]]) -> list[dict]:
    """Chunk every source, keeping only the first of any chunks with the same text."""
    out: list[dict] = []
    seen: set[str] = set()
    for url, text in sources:
        for c in chunk(url, text, 0):
            if c["text"] not in seen:
                seen.add(c["text"])
                out.append({**c, "chunk_id": f"k{len(out)}"})
    return out


async def fetch_url(client: httpx.AsyncClient, url: str) -> list[tuple[str, str]]:
    """GitHub repo links go through the API; anything else is fetched as a page."""
    parts = urlparse(url)
    bits = [b for b in parts.path.split("/") if b]
    if parts.netloc.endswith("github.com") and len(bits) >= 2:
        return await fetch_github(client, bits[0], bits[1].removesuffix(".git"))
    return await fetch_page(client, url)


URL_RE = re.compile(r"https?://[^\s<>()\"']+")
BARE_DOMAIN_RE = re.compile(
    r"\b(?:[a-zA-Z0-9-]+\.)+(?:com|org|net|io|ai|dev|app|co|edu|gov|info|xyz)\b"
    r"(?:/[^\s<>()\"']*)?",
    re.IGNORECASE,
)


def find_urls(text: str) -> list[str]:
    urls = [u.rstrip(".,;)") for u in URL_RE.findall(text)]
    scheme_spans = [m.span() for m in URL_RE.finditer(text)]
    for m in BARE_DOMAIN_RE.finditer(text):
        if any(s <= m.start() < e for s, e in scheme_spans):
            continue  # already caught by the full-URL match above
        urls.append("https://" + m.group().rstrip(".,;)"))
    return urls