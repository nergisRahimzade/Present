"""Fetching and chunking project sources (shared by the Scraper and the Verifier's chat mode)."""

from __future__ import annotations

import asyncio
import base64
import io
import os
import re
import unicodedata
from urllib.parse import urlparse

import httpx
import trafilatura

CHUNK_CHARS = 800
MAX_SOURCE_CHARS = 60_000  # per source, so one huge page can't crowd out the others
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

    async def get(url: str) -> httpx.Response:
        # a renamed or moved repo answers with a redirect
        return await client.get(url, headers=_gh_headers(), follow_redirects=True)

    def page(resp: httpx.Response, default: str) -> str:
        # keep the owner/repo of the link we were given, even if the repo was renamed, so
        # sources can be matched to the job's links (GitHub redirects the old address)
        _, blob, path = (resp.json().get("html_url") or "").partition("/blob/")
        return f"https://github.com/{owner}/{repo}/blob/{path}" if blob else default

    meta = await get(base)
    meta.raise_for_status()
    desc = meta.json().get("description") or ""
    if desc:
        out.append((f"https://github.com/{owner}/{repo}", f"{repo}: {desc}"))
    readme = await get(f"{base}/readme")
    if readme.status_code == 200:
        text = base64.b64decode(readme.json()["content"]).decode("utf-8", "replace")
        out.append((page(readme, base), text))
    for name in DEP_FILES:
        r = await get(f"{base}/contents/{name}")
        if r.status_code == 200:
            text = base64.b64decode(r.json()["content"]).decode("utf-8", "replace")
            out.append((page(r, name), f"[{name}]\n{text}"))
    return out


async def fetch_gist(client: httpx.AsyncClient, gist_id: str, url: str) -> list[tuple[str, str]]:
    """A gist's description and files."""
    resp = await client.get(f"https://api.github.com/gists/{gist_id}", headers=_gh_headers(),
                            follow_redirects=True)
    resp.raise_for_status()
    gist = resp.json()
    parts = [gist.get("description") or ""]
    parts += [f"[{name}]\n{f.get('content') or ''}" for name, f in gist["files"].items()]
    return [(url, "\n\n".join(p for p in parts if p.strip()))]


def pdf_text(data: bytes) -> str:
    """Text of a PDF, up to MAX_SOURCE_CHARS, with words split across lines rejoined."""
    from pypdf import PdfReader  # only needed for PDFs; not in every agent's venv

    out, size = [], 0
    for page in PdfReader(io.BytesIO(data)).pages:
        out.append(page.extract_text() or "")
        size += len(out[-1])
        if size >= MAX_SOURCE_CHARS:
            break
    # "\ufb01" (fi as one character) and the like, so "confidential" can be searched and quoted
    text = re.sub("[\ufb00-\ufb06]", lambda m: unicodedata.normalize("NFKC", m.group()),
                  "\n".join(out))
    text = re.sub(r"(?<![-\w])([A-Z]?[a-z]+)-\n([a-z]+)(?!-)", r"\1\2", text)
    # PDFs can hold NULs and broken characters that can't be stored as UTF-8
    return text.replace("\0", "").encode("utf-8", "ignore").decode("utf-8")


async def fetch_page(client: httpx.AsyncClient, url: str) -> list[tuple[str, str]]:
    """A web page or a PDF."""
    resp = await client.get(url, follow_redirects=True)
    resp.raise_for_status()
    if ("application/pdf" in resp.headers.get("content-type", "").lower()
            or (urlparse(url).path.lower().endswith(".pdf") and b"%PDF" in resp.content[:1024])):
        text = await asyncio.to_thread(pdf_text, resp.content)
        if not text.strip():
            raise ValueError("no readable text in this PDF (scanned images?)")
        return [(url, text)]
    text = trafilatura.extract(resp.text, include_comments=False) or ""
    if not text.strip():
        raise ValueError("no readable text (JS-only page?)")
    return [(url, text)]


async def fetch_arxiv(client: httpx.AsyncClient, paper_id: str) -> list[tuple[str, str]]:
    """The paper's HTML version, or its PDF when there is no (readable) HTML."""
    try:
        return await fetch_page(client, f"https://arxiv.org/html/{paper_id}")
    except (httpx.HTTPError, ValueError):
        return await fetch_page(client, f"https://arxiv.org/pdf/{paper_id}")


def _pieces(text: str) -> list[tuple[int, int]]:
    """(start, end) of each paragraph; ones over CHUNK_CHARS are split at line ends,
    then sentence ends, then anywhere. Papers come as one paragraph with no blank lines."""
    spans = [(0, len(text))]
    for sep in (r"\n\s*\n", r"\n", r"(?<=[.!?])\s+"):
        out = []
        for start, end in spans:
            if sep != r"\n\s*\n" and end - start <= CHUNK_CHARS:
                out.append((start, end))
                continue
            pos = start
            for m in re.finditer(sep, text[start:end]):
                out.append((pos, start + m.start()))
                pos = start + m.end()
            out.append((pos, end))
        spans = out
    return [(s, min(s + CHUNK_CHARS, end)) for start, end in spans
            for s in range(start, end, CHUNK_CHARS) if text[s:min(s + CHUNK_CHARS, end)].strip()]


def chunk(url: str, text: str, start_id: int) -> list[dict]:
    text = text[:MAX_SOURCE_CHARS]
    spans: list[list[int]] = []
    for start, end in _pieces(text):
        if spans and end - spans[-1][0] <= CHUNK_CHARS:
            spans[-1][1] = end
        else:
            spans.append([start, end])
    return [
        {"chunk_id": f"k{start_id + i}", "url": url, "text": text[s:e].strip(),
         "start_offset": s, "end_offset": e}
        for i, (s, e) in enumerate(spans)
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
    """GitHub repos go through the API, arXiv abstract links to the full paper;
    anything else is fetched as a page or PDF."""
    parts = urlparse(url)
    bits = [b for b in parts.path.split("/") if b]
    if parts.netloc.lower() == "gist.github.com" and len(bits) >= 2:
        return await fetch_gist(client, bits[1], url)
    if parts.netloc.lower() in {"github.com", "www.github.com"} and len(bits) >= 2:
        return await fetch_github(client, bits[0], bits[1].removesuffix(".git"))
    arxiv = parts.netloc.lower() in {"arxiv.org", "www.arxiv.org"}
    if arxiv and len(bits) >= 2 and bits[0] == "abs":
        return await fetch_arxiv(client, "/".join(bits[1:]))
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