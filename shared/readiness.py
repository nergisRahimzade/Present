"""Is an agent really ready? (used by /health and scripts/run_server.py)

uAgents answers a readiness probe: HEAD /submit with the header
x-uagents-address: <agent address>. A running agent that hosts that address
replies 200 with x-uagents-status: ready. Anything else (connection refused,
a 503, a 200 without that header, another agent on the port) is not ready.
"""

from __future__ import annotations

import httpx

from shared.config import PORTS, address_for


def _probe(name: str) -> tuple[str, dict]:
    return (f"http://127.0.0.1:{PORTS[name]}/submit",
            {"x-uagents-address": address_for(name)})


def _is_ready(resp: httpx.Response) -> bool:
    return resp.status_code == 200 and resp.headers.get("x-uagents-status") == "ready"


async def agent_ready_async(client: httpx.AsyncClient, name: str) -> bool:
    try:
        url, headers = _probe(name)
        return _is_ready(await client.head(url, headers=headers))
    except (httpx.HTTPError, KeyError, ValueError):
        return False


def agent_ready(name: str, timeout: float = 1.0) -> bool:
    try:
        url, headers = _probe(name)
        return _is_ready(httpx.head(url, headers=headers, timeout=timeout))
    except (httpx.HTTPError, KeyError, ValueError):
        return False
