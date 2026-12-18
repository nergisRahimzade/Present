"""Messages for selling the Verifier on its own (VERIFIER_SPEC §14).

Kept separate from shared/messages.py, which the pipeline agents share and
which must not change.
"""

from __future__ import annotations

from uagents import Model


class VerifyRequest(Model):
    claims: list[str]  # at most 20
    urls: list[str]  # at most 3


class ClaimResult(Model):
    claim: str
    verdict: str  # supported | contradicted | mismatch | not_enough_info | unverifiable
    quote: str = ""
    url: str | None = None


class VerifyResponse(Model):
    results: list[ClaimResult]
    error: str | None = None  # set when nothing could be checked (no LLM key, no readable link)
