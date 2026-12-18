"""Layer 4: code checks that can override the judge.

- Quote check: the quote must appear in its chunk (rapidfuzz partial ratio >= 90).
  The retry and the unverifiable verdict live in judge.judge_with_quote_check.
- Number check, README vs code, cross-source conflicts: not built yet.

Checks are plain functions with no LLM calls, so they're fast and testable.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

from rapidfuzz import fuzz

from .models import Chunk, Judgment

QUOTE_MATCH_THRESHOLD = 90

# Characters scraped pages and LLMs write differently; each maps to one character.
_SAME_CHARS = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u00a0": " ",
    }
)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass
class QuoteCheck:
    passed: bool
    score: float
    detail: str
    source_text: str = ""  # the passage as it is in the chunk, when found


def _normalize(text: str) -> tuple[str, list[int]]:
    """Lowercase, unify quotes and dashes, collapse whitespace.

    Also returns, for each character of the result, its index in the original
    text, so a match can be cut out of the original chunk.
    """
    chars: list[str] = []
    index: list[int] = []
    for i, ch in enumerate(text.translate(_SAME_CHARS)):
        if ch.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                index.append(i)
            continue
        lower = ch.lower()
        chars.append(lower if len(lower) == 1 else ch)
        index.append(i)
    while chars and chars[-1] == " ":
        chars.pop()
        index.pop()
    return "".join(chars), index


def _numbers(text: str) -> list[str]:
    return _NUMBER.findall(text)


def check_quote(judgment: Judgment, evidence: Mapping[str, list[Chunk]]) -> QuoteCheck:
    """Does the judgment's quote really appear in its chunk?

    Only supported and contradicted verdicts need a quote; other verdicts pass.
    The chunk must be one of the claim's own evidence chunks.
    """
    if judgment.verdict not in ("supported", "contradicted"):
        return QuoteCheck(True, 100, "no quote needed")

    chunks = {c.chunk_id: c for c in evidence.get(judgment.claim_id, [])}
    chunk = chunks.get(judgment.chunk_id or "")
    if chunk is None:
        return QuoteCheck(False, 0, f"chunk {judgment.chunk_id!r} is not in this claim's evidence")

    quote, _ = _normalize(judgment.quote)
    source, index = _normalize(chunk.text)
    if not quote:
        return QuoteCheck(False, 0, "no quote given")
    if len(quote) > len(source):
        # partial_ratio would match the chunk inside a longer, padded quote.
        return QuoteCheck(False, 0, "quote is longer than its chunk")

    start = source.find(quote)
    if start != -1:
        end, score = start + len(quote), 100.0
    else:
        match = fuzz.partial_ratio_alignment(quote, source)
        if match is None or match.score < QUOTE_MATCH_THRESHOLD:
            score = match.score if match else 0
            return QuoteCheck(False, score, f"quote not found in chunk (score {score:.0f})")
        start, end, score = match.dest_start, match.dest_end, match.score

    source_text = chunk.text[index[start] : index[end - 1] + 1]
    # A near match may hide a changed number ("90%" quoted, "72%" in the source).
    if _numbers(quote) != _numbers(source_text.lower()):
        return QuoteCheck(False, score, "quote's numbers differ from the source")
    return QuoteCheck(True, score, f"found in chunk (score {score:.0f})", source_text)
