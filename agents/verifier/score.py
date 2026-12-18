"""Layer 5: confidence, groundedness and the fix loop (VERIFIER_SPEC §9).

- confidence(): unverifiable 0.0; code changed the verdict 0.5; else
  round(0.5 + 0.5 * retrieval_score, 2).
- groundedness(): supported / all claims of the full script; 1.0 with no claims.
- failed_claim_ids(): contradicted, not_enough_info, mismatch, unverifiable.
- next_step(): version 1 with failures -> "fix"; otherwise "verified" (at most
  MAX_FIX_LOOPS fix loops; version 2 always ends in Verified).
- changed_sentences() / carry_over(): version 2 re-verifies only sentences whose
  text changed since version 1; the other sentences keep their claims.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal

from .config import MAX_FIX_LOOPS
from .models import FAILED_VERDICTS, Chunk, Claim, Judgment, Sentence, VerifiedClaim
from .retrieve import Hit, retrieval_score


def confidence(judgment: Judgment, retrieval: float) -> float:
    if judgment.verdict == "unverifiable":
        return 0.0
    if any(c.status == "changed" for c in judgment.checks):
        return 0.5
    return round(min(max(0.5 + 0.5 * retrieval, 0.0), 1.0), 2)


def combine(
    claims: Sequence[Claim],
    judgments: Sequence[Judgment],
    hits: Mapping[str, Sequence[Hit]],
    chunks: Sequence[Chunk],
    version: int,
) -> list[VerifiedClaim]:
    """One VerifiedClaim (a claims-table row) per claim, in claim order."""
    by_id = {j.claim_id: j for j in judgments}
    url_of = {c.chunk_id: c.url for c in chunks}
    out = []
    for claim in claims:
        j = by_id[claim.claim_id]
        conflict = j.conflict
        if conflict is not None and conflict.chunk_a and not conflict.url_a:
            conflict = conflict.model_copy(update={"url_a": url_of.get(conflict.chunk_a)})
        out.append(
            VerifiedClaim(
                claim_id=claim.claim_id,
                version=version,
                sentence_id=claim.sentence_id,
                text=claim.text,
                type=claim.type,
                entity=claim.entity,
                judge_verdict=j.judge_verdict,
                verdict=j.verdict,
                quote=j.quote,
                chunk_id=j.chunk_id,
                url=url_of.get(j.chunk_id or ""),
                reasoning=j.reasoning,
                confidence=confidence(j, retrieval_score(hits.get(claim.claim_id, []))),
                checks=j.checks,
                conflict=conflict,
            )
        )
    return out


def groundedness(claims: Sequence[VerifiedClaim]) -> float:
    """Share of supported claims over the full script, 0-1. No claims -> 1.0."""
    if not claims:
        return 1.0
    return round(sum(c.verdict == "supported" for c in claims) / len(claims), 4)


def failed_claim_ids(claims: Sequence[VerifiedClaim]) -> list[str]:
    return [c.claim_id for c in claims if c.verdict in FAILED_VERDICTS]


def next_step(version: int, failed: Sequence[str]) -> Literal["fix", "verified"]:
    return "fix" if failed and version <= MAX_FIX_LOOPS else "verified"


def changed_sentences(current: Sequence[Sentence], previous: Sequence[Sentence]) -> list[str]:
    """Ids of sentences that are new or whose text differs from the previous version."""
    before = {s.sentence_id: s.text.strip() for s in previous}
    return [s.sentence_id for s in current if before.get(s.sentence_id) != s.text.strip()]


def carry_over(
    previous: Sequence[VerifiedClaim], current: Sequence[Sentence], changed: Sequence[str]
) -> list[VerifiedClaim]:
    """Previous claims of sentences still in the script and unchanged."""
    keep = {s.sentence_id for s in current} - set(changed)
    return [c for c in previous if c.sentence_id in keep]


def in_script_order(
    claims: Sequence[VerifiedClaim], sentences: Sequence[Sentence]
) -> list[VerifiedClaim]:
    position = {s.sentence_id: i for i, s in enumerate(sentences)}
    kept = [c for c in claims if c.sentence_id in position]
    return sorted(kept, key=lambda c: position[c.sentence_id])  # stable within a sentence


def rejected_quotes(claims: Sequence[VerifiedClaim]) -> list[dict]:
    """Every quote the quote check rejected, with what happened next (for the website).

    outcome: "accepted on retry" | "rejected again" | "unverifiable after retry"
    | "not_enough_info on retry"
    """
    out = []
    for claim in claims:
        quote_checks = [c for c in claim.checks if c.name == "quote"]
        for i, qc in enumerate(quote_checks):
            if qc.status != "fail":
                continue
            nxt = quote_checks[i + 1] if i + 1 < len(quote_checks) else None
            if nxt is not None:
                outcome = "rejected again" if nxt.status == "fail" else "accepted on retry"
            elif claim.verdict == "unverifiable":
                outcome = "unverifiable after retry"
            else:
                outcome = "not_enough_info on retry"
            out.append(
                {
                    "claim_id": claim.claim_id,
                    "quote": qc.quote,
                    "chunk_id": qc.chunk_id,
                    "match_score": qc.score,
                    "outcome": outcome,
                }
            )
    return out
