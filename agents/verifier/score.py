"""Layer 5: scoring and the fix loop.

- confidence(): how sure the verifier is of one verdict, from the verdict, the
  retrieval score and the code checks.
- groundedness(): the share of claims that end supported.
- failed_sentence_ids(): the sentences to send back in one FixRequest.
- merge_versions(): version 2 re-verifies only rewritten sentences and keeps the
  version 1 results for the rest. The loop runs at most once (the agent sends
  Verified after version 2 whatever the score).
- rejected_quotes(): every quote the quote check threw out, for the website.

Opinions no source could settle (qualitative claims that end not_enough_info or
unverifiable) don't count toward the score and are never sent back for a fix:
"judges will love it" can't be proven, and rewriting it away helps nobody.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .models import Claim, Judgment, VerifiedClaim
from .retrieve import Hit

_CODE_CHECKS = {"number", "readme_vs_code"}


def confidence(judgment: Judgment, hits: Sequence[Hit]) -> float:
    """0-1. Starts from the verdict, then:

    - supported / contradicted / mismatch: + up to 0.2 for how well the quoted
      chunk matched the claim in retrieval
    - not_enough_info: + up to 0.2 for how badly even the best chunk matched
    - + 0.1 for a quote found word for word, - 0.15 if a quote was ever rejected
    - + 0.1 for each code check (number, README vs code): they're deterministic
    unverifiable is always 0.2.
    """
    if judgment.verdict == "unverifiable":
        return 0.2
    best = max((h.score for h in hits), default=0.0)
    if judgment.verdict == "not_enough_info":
        value = 0.5 + 0.2 * (1 - best)
    else:
        quoted = [h.score for h in hits if h.chunk.chunk_id == judgment.chunk_id]
        value = 0.6 + 0.2 * (quoted[0] if quoted else 0.0)

    quote_checks = [c for c in judgment.checks if c.name == "quote"]
    if quote_checks and quote_checks[-1].passed and quote_checks[-1].score == 100:
        value += 0.1
    if any(not c.passed for c in quote_checks):
        value -= 0.15
    value += 0.1 * sum(c.name in _CODE_CHECKS for c in judgment.checks)
    return round(min(max(value, 0.05), 0.99), 2)


def combine(
    claims: Sequence[Claim],
    judgments: Sequence[Judgment],
    hits: Mapping[str, Sequence[Hit]],
    version: int,
) -> list[VerifiedClaim]:
    """One VerifiedClaim per claim, in claim order."""
    by_id = {j.claim_id: j for j in judgments}
    out = []
    for claim in claims:
        j = by_id[claim.claim_id]
        out.append(
            VerifiedClaim(
                claim_id=claim.claim_id,
                sentence_id=claim.sentence_id,
                version=version,
                text=claim.text,
                type=claim.type,
                verdict=j.verdict,
                quote=j.quote,
                chunk_id=j.chunk_id,
                reasoning=j.reasoning,
                confidence=confidence(j, hits.get(claim.claim_id, [])),
                checks=j.checks,
            )
        )
    return out


def counts_toward_score(claim: VerifiedClaim) -> bool:
    """False for opinions no source settled; see the module docstring."""
    return not (
        claim.type == "qualitative" and claim.verdict in ("not_enough_info", "unverifiable")
    )


def groundedness(claims: Sequence[VerifiedClaim]) -> float:
    """Share of counted claims that are supported, 0-1 (0 when nothing can be counted)."""
    counted = [c for c in claims if counts_toward_score(c)]
    if not counted:
        return 0.0
    return round(sum(c.verdict == "supported" for c in counted) / len(counted), 4)


def failed_sentence_ids(claims: Sequence[VerifiedClaim]) -> list[str]:
    """Sentences with at least one counted claim that isn't supported, in script order."""
    failed: list[str] = []
    for c in claims:
        if counts_toward_score(c) and c.verdict != "supported" and c.sentence_id not in failed:
            failed.append(c.sentence_id)
    return failed


def sentences_to_verify(
    sentence_ids: Sequence[str], version: int, rewritten: Sequence[str] = ()
) -> list[str]:
    """Version 1: every sentence. Later versions: only rewritten sentences still in the script."""
    if version <= 1:
        return list(sentence_ids)
    changed = set(rewritten)
    return [s for s in sentence_ids if s in changed]


def merge_versions(
    previous: Sequence[VerifiedClaim],
    fresh: Sequence[VerifiedClaim],
    sentence_ids: Sequence[str],
) -> list[VerifiedClaim]:
    """The claims of the current script: fresh results for re-verified sentences,
    earlier results for the others. Claims of sentences no longer in the script
    (the Pitch agent dropped them) are left out. Ordered by sentence, then claim.
    """
    redone = {c.sentence_id for c in fresh}
    position = {s: i for i, s in enumerate(sentence_ids)}
    kept = [c for c in previous if c.sentence_id in position and c.sentence_id not in redone]
    current = [c for c in [*kept, *fresh] if c.sentence_id in position]
    return sorted(current, key=lambda c: position[c.sentence_id])  # stable within a sentence


def rejected_quotes(claims: Sequence[VerifiedClaim]) -> list[dict]:
    """Every quote the quote check rejected, with what happened next.

    outcome: "accepted on retry" | "not_enough_info on retry" | "rejected again"
    | "unverifiable after retry".
    """
    out = []
    for claim in claims:
        quote_checks = [c for c in claim.checks if c.name == "quote"]
        for i, check in enumerate(quote_checks):
            if check.passed:
                continue
            nxt = quote_checks[i + 1] if i + 1 < len(quote_checks) else None
            if nxt is None:
                outcome = "unverifiable after retry"
            elif not nxt.passed:
                outcome = "rejected again"
            elif nxt.quote:
                outcome = "accepted on retry"
            else:
                outcome = "not_enough_info on retry"
            out.append(
                {
                    "claim_id": claim.claim_id,
                    "quote": check.quote,
                    "chunk_id": check.chunk_id,
                    "match_score": check.score,
                    "outcome": outcome,
                }
            )
    return out
