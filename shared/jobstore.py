"""Async helpers agents use to read and write the job store by job_id."""

from __future__ import annotations

import os
import traceback

import httpx

from shared.config import JOBSTORE_URL


def _headers() -> dict:
    token = os.getenv("JOBSTORE_TOKEN", "").strip()
    return {"X-Jobstore-Token": token} if token else {}


async def _req(method: str, path: str, json=None):
    async with httpx.AsyncClient(timeout=30, headers=_headers()) as client:
        resp = await client.request(method, f"{JOBSTORE_URL}{path}", json=json)
        resp.raise_for_status()
        return resp.json()


async def get_job(job_id: str) -> dict:
    return await _req("GET", f"/jobs/{job_id}")


async def get(job_id: str, part: str):
    """part: brief | chunks | scripts | claims | reports | outputs"""
    return await _req("GET", f"/jobs/{job_id}/{part}")


async def put(job_id: str, part: str, data):
    return await _req("POST", f"/jobs/{job_id}/{part}", json=data)


async def status(job_id: str, value: str, error: str | None = None):
    return await _req("POST", f"/jobs/{job_id}/status", json={"status": value, "error": error})


async def event(job_id: str, agent: str, message: str, level: str = "info"):
    return await _req("POST", f"/jobs/{job_id}/events",
                      json={"agent": agent, "message": message, "level": level})


class SendFailed(RuntimeError):
    pass


async def send_next(ctx, to: str, msg) -> None:
    """Send a pipeline message to one of our agents and raise if it can't be delivered.

    The caller's `except` then marks the job failed, naming who couldn't be reached.
    In mailbox mode "sent" (queued at Agentverse) counts as success.
    """
    from uagents_core.types import DeliveryStatus

    from shared.config import address_for

    status = await ctx.send(address_for(to), msg)
    if status is not None and status.status == DeliveryStatus.FAILED:
        raise SendFailed(f"could not reach the {to} agent ({status.detail})")


async def fail(job_id: str, agent: str, exc: BaseException):
    """Mark the job failed and record why. Never raises."""
    detail = f"{type(exc).__name__}: {exc}"
    try:
        await event(job_id, agent, detail, level="error")
        await status(job_id, "failed", error=f"{agent}: {detail}")
    except Exception:  # job store down: nothing more we can do
        traceback.print_exc()
