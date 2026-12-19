"""Finds a paper's code or dataset page with one paid web search through Glasser.

Glasser (https://glasser.ai) sells third-party APIs behind one remote MCP server. We run
its Brave web search: a flat $0.005 per search, and provider errors are free. (Its Google
search is cheaper, but hides most links behind google.com redirects.)

Needs GLASSER_API_KEY in .env (without it the Scraper skips this step) and the MCP extra: pip install "fetch-hackkit[mcp]".
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from urllib.parse import urlparse

from shared import config  # noqa: F401  (loads .env)

MCP_URL = "https://api.glasser.ai/mcp"
SEARCH = {"provider": "brave", "endpoint": "/web/search"}
TIMEOUT_SEC = 20
MAX_RESULTS = 2

# Where datasets live: host -> first path part(s) that mean "a dataset or record"
DATA_HOSTS = {"huggingface.co": {"datasets"}, "kaggle.com": {"datasets", "c", "competitions"},
              "zenodo.org": {"record", "records"}, "figshare.com": {"articles"},
              "data.mendeley.com": {"datasets"}, "archive.ics.uci.edu": {"dataset", "ml"}}
NOT_REPO_OWNERS = {"topics", "search", "orgs", "sponsors", "collections", "marketplace",
                   "features", "login", "trending", "explore"}
# Repos about papers rather than of one
LIST_RE = re.compile(r"awesome|reading|papers?\b|notes|summar|survey|course|curated", re.I)
STOPWORDS = {"a", "an", "the", "of", "for", "and", "or", "in", "on", "with", "to", "from", "by",
             "is", "are", "all", "you", "need", "via", "using", "towards", "toward", "new"}


class GlasserError(RuntimeError):
    pass


def _key() -> str:
    return os.getenv("GLASSER_API_KEY", "").strip()


def available() -> bool:
    return bool(_key())


def warn_if_no_key() -> None:
    if not available():
        logging.getLogger("glasser").warning(
            "\n%s\nGLASSER_API_KEY is not set: the Scraper will NOT search for code or dataset "
            "links.\nGet a key at https://glasser.ai and add it to .env.\n%s", "!" * 78, "!" * 78)


def _first_error(exc: BaseException) -> BaseException:
    """MCP errors arrive wrapped in exception groups."""
    while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
        exc = exc.exceptions[0]
    return exc


async def _run_search(query: str) -> list[dict]:
    from fetch_hackkit.mcp import call_mcp_tool

    result = await call_mcp_tool(
        MCP_URL, "run",
        {**SEARCH, "input": {"q": query[:600]}, "idempotency_key": str(uuid.uuid4())},
        headers={"Authorization": f"Bearer {_key()}"})
    if isinstance(result, str):
        result = json.loads(result)
    if result.get("error"):
        raise GlasserError(str(result["error"])[:200])
    http_status = (result.get("provider_response") or {}).get("http_status") or 200
    if result.get("status") != "COMPLETED" or http_status >= 400:
        raise GlasserError(f"search {result.get('status')}, provider answered {http_status}")
    return ((result.get("output") or {}).get("web") or {}).get("results") or []


async def search(title: str) -> list[dict]:
    """One paid search for the paper's code or dataset. Raises GlasserError on any failure."""
    if not _key():
        raise GlasserError("GLASSER_API_KEY is not set")
    try:
        return await asyncio.wait_for(_run_search(f"{title} github OR dataset"), TIMEOUT_SEC)
    except TimeoutError:
        raise GlasserError(f"no answer within {TIMEOUT_SEC} s") from None
    except GlasserError:
        raise
    except Exception as exc:
        err = _first_error(exc)
        first_line = (str(err).splitlines() or [""])[0][:200]
        raise GlasserError(f"{type(err).__name__}: {first_line}") from exc


def _words(text: str) -> set[str]:
    """Meaningful words, with a plural "s" dropped so "attacks" matches "attack"."""
    return {w.removesuffix("s") for w in re.findall(r"[a-z0-9]+", text.lower())
            if len(w) > 2 and w not in STOPWORDS}


def page_of(url: str) -> str | None:
    """The repo, gist, dataset or project page a link belongs to; None for anything else."""
    parts = urlparse(url)
    host = (parts.netloc or "").lower().removeprefix("www.")
    bits = [b for b in parts.path.split("/") if b]
    if host in {"github.com", "gitlab.com"}:
        if len(bits) >= 2 and bits[0].lower() not in NOT_REPO_OWNERS:
            return f"https://{host}/{bits[0]}/{bits[1].removesuffix('.git')}"
    elif host == "gist.github.com" and len(bits) >= 2:
        return f"https://{host}/{bits[0]}/{bits[1]}"
    elif host.endswith(".github.io"):
        return f"https://{host}/{'/'.join(bits[:1])}"
    elif host in DATA_HOSTS and len(bits) >= 2 and bits[0] in DATA_HOSTS[host]:
        return f"https://{host}/{'/'.join(bits)}"
    return None


def is_code_or_data(url: str) -> bool:
    """A repo, gist or dataset. A project page may only repeat the paper's own claims, so it
    is no evidence for them."""
    page = page_of(url)
    return bool(page) and not (urlparse(page).hostname or "").endswith(".github.io")


def _same(url: str) -> str:
    return (page_of(url) or url).lower().rstrip("/")


def pick_sources(results: list[dict], title: str, known: list[str],
                 paper_text: str = "") -> list[str]:
    """Up to MAX_RESULTS pages that look like this paper's code or data, best first.

    known: links the job already has. A page counts if the paper itself links to it, if the
    result names the paper's full title, or if two words of the title are in the page's name.
    """
    have = {_same(u) for u in known}
    wanted = _words(title)
    phrase = " ".join(re.findall(r"[a-z0-9]+", title.lower()))
    paper = re.sub(r"\s+", "", paper_text.lower())
    scored: dict[str, tuple[int, int]] = {}
    for rank, r in enumerate(results):
        page = page_of(str(r.get("url") or ""))
        if not page or _same(page) in have or page in scored:
            continue
        name = urlparse(page).path.split("/", 2)[-1] if "github.io" not in page else page
        text = re.sub(r"<[^>]+>", "", f"{r.get('title', '')} {r.get('description', '')}")
        linked = _same(page).removeprefix("https://") in paper
        titled = phrase in " ".join(re.findall(r"[a-z0-9]+", text.lower()))
        in_name = len(wanted & _words(name))
        if not linked and (LIST_RE.search(name) or not (titled or in_name >= 2)):
            continue
        is_code = ".github.io" not in page
        scored[page] = (8 * linked + 4 * is_code + 3 * titled + min(in_name, 3), -rank)
    return sorted(scored, key=scored.__getitem__, reverse=True)[:MAX_RESULTS]
