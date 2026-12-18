"""Job store client for one job, over the repo's shared.jobstore helpers.

The only module of the verifier (with verifier_agent.py) that touches the
network. pipeline.py takes any object with these methods, so tests pass a fake.
"""

from __future__ import annotations

import re

import httpx
from shared import jobstore


class JobStore:
    def __init__(self, job_id: str, agent: str = "verifier") -> None:
        self.job_id = job_id
        self.agent = agent

    async def job(self) -> dict:
        return await jobstore.get_job(self.job_id)

    async def brief(self) -> dict | None:
        return await jobstore.get(self.job_id, "brief")

    async def script(self, version: int) -> dict | None:
        scripts = await jobstore.get(self.job_id, "scripts")
        return next((s for s in scripts if s["version"] == version), None)

    async def chunks(self) -> list[dict]:
        return await jobstore.get(self.job_id, "chunks")

    async def put_chunks(self, items: list[dict]) -> None:
        await jobstore.put(self.job_id, "chunks", items)  # replaces the job's chunks

    async def claims(self) -> list[dict]:
        return await jobstore.get(self.job_id, "claims")

    async def put_claims(self, items: list[dict]) -> None:
        if items:
            await jobstore.put(self.job_id, "claims", items)  # upsert by (claim_id, version)

    async def reports(self) -> list[dict]:
        return await jobstore.get(self.job_id, "reports")

    async def put_report(self, report: dict) -> None:
        await jobstore.put(self.job_id, "reports", report)

    async def set_output(self, kind: str, value: object) -> None:
        await jobstore.put(self.job_id, "outputs", {"kind": kind, "value": str(value)})

    async def set_status(self, status: str) -> None:
        await jobstore.status(self.job_id, status)

    async def event(self, message: str, level: str = "info") -> None:
        await jobstore.event(self.job_id, self.agent, message, level)


_REPO = re.compile(r"https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)")


async def fetch_dependency_files(urls: list[str]) -> list[tuple[str, str]]:
    """requirements.txt / pyproject.toml / package.json of the first GitHub repo among
    the job's links, via the GitHub contents API (GITHUB_TOKEN if set). [(url, text)]"""
    from shared.sources import DEP_FILES, fetch_github

    for url in urls:
        match = _REPO.match(url)
        if not match:
            continue
        owner, repo = match.group(1), match.group(2).removesuffix(".git")
        async with httpx.AsyncClient(timeout=20) as client:
            sources = await fetch_github(client, owner, repo)
        return [(u, t) for u, t in sources if any(t.startswith(f"[{n}]") for n in DEP_FILES)]
    return []
