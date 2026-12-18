"""Layer 1: claim extraction.

One LLM call with structured output splits each script sentence into atomic
claims {claim_id, sentence_id, text, type}, typed numeric | tech | feature |
qualitative.

The LLM only proposes claims. Code assigns the claim ids and makes sure every
sentence ends up with at least one claim, so no sentence escapes verification.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from .models import Claim, ClaimType, Sentence, StructuredLLM

SYSTEM = """You split pitch-script sentences into atomic, checkable claims.

Rules:
- An atomic claim states exactly one fact. Split compound sentences:
  "Built with React and FastAPI" -> "Built with React" and "Built with FastAPI".
- Keep the sentence's own wording. Never add facts, numbers or names that the
  sentence does not contain.
- Give each claim the sentence_id of the sentence it came from.
- Type every claim:
  - numeric: states a number, percentage, count, time or money ("90% accuracy")
  - tech: names a language, framework, library, API or service ("built with React")
  - feature: says what the product does or supports ("supports 3 languages")
  - qualitative: opinion, framing or filler that no source could prove or disprove
    ("judges will love it", "thank you")
- If a claim fits both numeric and feature, use numeric.
- Every sentence gets at least one claim. A sentence with nothing checkable
  gets one qualitative claim with the sentence's text."""


class _ProposedClaim(BaseModel):
    sentence_id: str
    text: str
    type: ClaimType


class _ExtractionOutput(BaseModel):
    claims: list[_ProposedClaim]


def _prompt(sentences: list[Sentence]) -> str:
    lines = "\n".join(f"[{s.sentence_id}] {s.text}" for s in sentences)
    return f"Split these sentences into atomic claims:\n\n{lines}"


def _fallback_type(text: str) -> ClaimType:
    """Type for a sentence the LLM skipped: numeric if it has a digit, else feature.

    feature, not qualitative, so a skipped sentence is still checked strictly.
    """
    return "numeric" if re.search(r"\d", text) else "feature"


async def extract_claims(sentences: list[Sentence], llm: StructuredLLM) -> list[Claim]:
    """Split sentences into typed claims, in script order.

    Claim ids are "<sentence_id>-c<n>" (n starts at 1), so a claim id always
    tells the Pitch agent which sentence to rewrite.
    """
    if not sentences:
        return []

    output = await llm.structured(_prompt(sentences), _ExtractionOutput, system=SYSTEM)

    by_sentence: dict[str, list[_ProposedClaim]] = {s.sentence_id: [] for s in sentences}
    for proposed in output.claims:
        text = proposed.text.strip()
        # Drop claims for sentence ids we never sent, and empty claims.
        if proposed.sentence_id in by_sentence and text:
            by_sentence[proposed.sentence_id].append(proposed.model_copy(update={"text": text}))

    claims: list[Claim] = []
    for sentence in sentences:
        proposed_claims = by_sentence[sentence.sentence_id] or [
            _ProposedClaim(
                sentence_id=sentence.sentence_id,
                text=sentence.text.strip(),
                type=_fallback_type(sentence.text),
            )
        ]
        for n, proposed in enumerate(proposed_claims, start=1):
            claims.append(
                Claim(
                    claim_id=f"{sentence.sentence_id}-c{n}",
                    sentence_id=sentence.sentence_id,
                    text=proposed.text,
                    type=proposed.type,
                )
            )
    return claims
