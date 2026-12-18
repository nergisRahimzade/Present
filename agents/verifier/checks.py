"""Layer 4: code checks that can override the judge (VERIFIER_SPEC §8.1-8.5).

Order: quote (8.1, inside judge.judge_with_quote_check, because a failed quote
is re-judged) -> number (8.2) -> dependency (8.3) -> conflict (8.4).
Once a claim is unverifiable, no later check changes it.

Every check is a plain function with no LLM call. Each records a CheckResult
{name, status: pass|fail|changed|skipped, ...} on the claim; "changed" means
code overrode the judge (the judge's verdict stays in judge_verdict).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from .config import FUZZ_THRESHOLD, QUOTE_MAX_WORDS
from .deps import Dependencies, dependencies, line_with, lookup
from .models import CheckResult, Chunk, Claim, Conflict, Judgment, check

# --- 8.1 Quote check -----------------------------------------------------------------

# Characters scraped pages and LLMs write differently; each maps to one character.
_SAME_CHARS = {
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u2032": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u2033": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
    "\u2015": "-", "\u2212": "-",
}  # fmt: skip


@dataclass
class QuoteCheck:
    passed: bool
    score: float
    detail: str
    source_text: str = ""  # the passage as it is in the chunk, when found


def normalize(text: str) -> tuple[str, list[int]]:
    """NFKC, curly quotes -> straight, dashes -> '-', collapsed whitespace, lowercase.

    Also returns, for each character of the result, its index in the original
    text, so a match can be cut out of the original chunk.
    """
    chars: list[str] = []
    index: list[int] = []
    for i, original in enumerate(text):
        for ch in unicodedata.normalize("NFKC", original):
            ch = _SAME_CHARS.get(ch, ch)
            if ch.isspace():
                if chars and chars[-1] != " ":
                    chars.append(" ")
                    index.append(i)
                continue
            for low in ch.lower():
                chars.append(low)
                index.append(i)
    while chars and chars[-1] == " ":
        chars.pop()
        index.pop()
    return "".join(chars), index


_DIGITS = re.compile(r"\d+(?:[.,]\d+)*")


def check_quote(judgment: Judgment, evidence: Mapping[str, list[Chunk]]) -> QuoteCheck:
    """Does the judgment's quote really appear in its chunk?

    Only supported / contradicted need a quote; other verdicts pass. The chunk must
    be one of the claim's own evidence chunks.
    """
    if judgment.verdict not in ("supported", "contradicted"):
        return QuoteCheck(True, 100, "no quote needed")
    chunks = {c.chunk_id: c for c in evidence.get(judgment.claim_id, [])}
    return quote_in_chunk(judgment.quote, chunks.get(judgment.chunk_id or ""), judgment.chunk_id)


def quote_in_chunk(quote_text: str, chunk: Chunk | None, chunk_id: str | None) -> QuoteCheck:
    if chunk is None:
        return QuoteCheck(False, 0, f"chunk {chunk_id!r} is not in this claim's evidence")
    quote, _ = normalize(quote_text)
    source, index = normalize(chunk.text)
    if not quote:
        return QuoteCheck(False, 0, "no quote given")
    if len(quote_text.split()) > QUOTE_MAX_WORDS:
        return QuoteCheck(False, 0, f"quote is longer than {QUOTE_MAX_WORDS} words")
    if len(quote) > len(source):
        # partial_ratio would match the chunk inside a longer, padded quote.
        return QuoteCheck(False, 0, "quote is longer than its chunk")

    start = source.find(quote)
    if start != -1:
        end, score = start + len(quote), 100.0
    else:
        match = fuzz.partial_ratio_alignment(quote, source)
        if match is None or match.score < FUZZ_THRESHOLD:
            score = match.score if match else 0
            return QuoteCheck(False, score, f"quote not found in chunk (score {score:.0f})")
        start, end, score = match.dest_start, match.dest_end, match.score

    source_text = chunk.text[index[start] : index[end - 1] + 1]
    # A near match may hide a changed number ("90%" quoted, "72%" in the source).
    if _DIGITS.findall(quote) != _DIGITS.findall(normalize(source_text)[0]):
        return QuoteCheck(False, score, "quote's numbers differ from the source")
    return QuoteCheck(True, score, f"found in chunk (score {score:.0f})", source_text)


# --- 8.2 Number check ----------------------------------------------------------------

_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen", "twenty"]  # fmt: skip
_WORD_VALUES = {w: float(i) for i, w in enumerate(_WORDS) if i >= 1}
_NUMBER = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?"  # 1,000 · 3.5 · 95
    r"(?:\s*(%)|\s+(percent)\b|([kKmM])\b)?"  # 95% · 95 percent · 2k · 1.5M
    r"|\b(" + "|".join(_WORD_VALUES) + r")\b",  # one-twenty
    re.IGNORECASE,
)
_SCALE = {"k": 1_000.0, "m": 1_000_000.0}


def numbers_in(text: str) -> set[float]:
    """Numbers in a text as floats: "1,000" -> 1000, "2k" -> 2000, "95 percent" -> 95,
    "three" -> 3. Units other than k / M are ignored."""
    found: set[float] = set()
    for whole, frac, _pct, _percent, suffix, word in _NUMBER.findall(text):
        if word:
            found.add(_WORD_VALUES[word.lower()])
            continue
        value = float(whole.replace(",", "") + (frac or ""))
        if suffix:
            value *= _SCALE[suffix.lower()]
        found.add(round(value, 9))
    return found


def _fmt(values: set[float]) -> str:
    return ", ".join(f"{v:g}" for v in sorted(values))


def number_check(claim: Claim, judgment: Judgment) -> tuple[CheckResult, Judgment] | None:
    """Every number in a supported claim must be among the quote's numbers.

    Other numbers in the quote -> contradicted; no numbers in the quote ->
    not_enough_info. None when it doesn't apply (not supported, or no numbers).
    """
    claimed = numbers_in(claim.text)
    if judgment.verdict != "supported" or not claimed:
        return None
    quoted = numbers_in(judgment.quote)
    missing = claimed - quoted
    if not missing:
        return check("number", "pass", f"{_fmt(claimed)} found in the quote"), judgment
    if quoted:
        detail = f"claim says {_fmt(missing)}, source says {_fmt(quoted)}"
        verdict = "contradicted"
    else:
        detail = f"the quote doesn't state {_fmt(missing)}"
        verdict = "not_enough_info"
    return check("number", "changed", detail), judgment.model_copy(
        update={"verdict": verdict, "reasoning": f"Number check: {detail}."}
    )


# --- 8.3 Dependency check (README vs code) -------------------------------------------


def dependency_check(
    claim: Claim, judgment: Judgment, deps: Dependencies
) -> tuple[CheckResult, Judgment] | None:
    """The §8.3 table, for tech claims. None for other claim types."""
    if claim.type != "tech":
        return None
    found = lookup(claim.entity, claim.text, deps)
    fields = {"package": found.package, "file": found.file, "searched": found.searched or None}

    if judgment.verdict == "unverifiable":
        return check("readme_vs_code", "skipped", "claim is unverifiable", **fields), judgment
    if found.outcome == "skipped":
        return check("readme_vs_code", "skipped", found.detail, **fields), judgment
    if judgment.verdict == "contradicted":
        detail = f"{found.detail}; the judge's contradicted verdict stands"
        return check("readme_vs_code", "skipped", detail, **fields), judgment

    if found.outcome == "found":
        if judgment.verdict == "supported":
            return check("readme_vs_code", "pass", found.detail, **fields), judgment
        # not_enough_info: the dependency file proves what the README didn't
        assert found.chunk is not None
        upgraded = judgment.model_copy(
            update={
                "verdict": "supported",
                "quote": line_with(found.chunk, found.package or ""),
                "chunk_id": found.chunk.chunk_id,
                "reasoning": f"Dependency check: {found.detail}.",
            }
        )
        return check("readme_vs_code", "changed", found.detail, result="pass", **fields), upgraded

    # missing from dependency files of its ecosystem
    if judgment.verdict == "supported":
        conflict = Conflict(
            quote_a=judgment.quote,
            chunk_a=judgment.chunk_id,
            quote_b=f"not found in {', '.join(found.searched)}",
        )
        mismatch = judgment.model_copy(
            update={
                "verdict": "mismatch",
                "conflict": conflict,
                "reasoning": f"README vs code: {found.detail}.",
            }
        )
        return check("readme_vs_code", "changed", found.detail, **fields), mismatch
    return check("readme_vs_code", "fail", found.detail, **fields), judgment


# --- 8.4 Cross-source conflict check -------------------------------------------------


def conflict_check(
    claim: Claim, judgment: Judgment, evidence: Mapping[str, list[Chunk]]
) -> tuple[CheckResult, Judgment] | None:
    """Confirm the judge's conflict: two quotes found in their chunks, different URLs,
    and for numeric claims different numbers. Then mismatch; otherwise drop it."""
    raw = judgment.conflict
    if raw is None or raw.chunk_b is None:  # none, or the dependency check's own conflict
        return None
    if judgment.verdict == "unverifiable":
        return None
    chunks = {c.chunk_id: c for c in evidence.get(judgment.claim_id, [])}
    a = quote_in_chunk(raw.quote_a, chunks.get(raw.chunk_a or ""), raw.chunk_a)
    b = quote_in_chunk(raw.quote_b, chunks.get(raw.chunk_b or ""), raw.chunk_b)
    problem = ""
    if not a.passed:
        problem = f"quote a: {a.detail}"
    elif not b.passed:
        problem = f"quote b: {b.detail}"
    elif chunks[raw.chunk_a or ""].url == chunks[raw.chunk_b or ""].url:
        problem = "both quotes come from the same URL"
    elif (claim.type == "numeric" or numbers_in(claim.text)) and numbers_in(
        a.source_text
    ) == numbers_in(b.source_text):
        problem = "the two quotes give the same numbers"
    if problem:
        dropped = judgment.model_copy(update={"conflict": None})
        return check("conflict", "fail", f"conflict not confirmed: {problem}"), dropped

    conflict = Conflict(
        quote_a=a.source_text,
        chunk_a=raw.chunk_a,
        url_a=chunks[raw.chunk_a or ""].url,
        quote_b=b.source_text,
        chunk_b=raw.chunk_b,
        url_b=chunks[raw.chunk_b or ""].url,
    )
    mismatch = judgment.model_copy(
        update={
            "verdict": "mismatch",
            "conflict": conflict,
            "reasoning": f"Sources disagree: {conflict.url_a} vs {conflict.url_b}.",
        }
    )
    return check("conflict", "changed", "two sources give different values"), mismatch


# --- Running them in order -----------------------------------------------------------


def apply_code_checks(
    claims: Sequence[Claim],
    judgments: Sequence[Judgment],
    chunks: Sequence[Chunk],
    evidence: Mapping[str, list[Chunk]] | None = None,
) -> list[Judgment]:
    """Number -> dependency -> conflict checks after the judge (the quote check already
    ran). Unverifiable claims are never changed."""
    by_id = {c.claim_id: c for c in claims}
    deps = dependencies(chunks)
    evidence = evidence or {}
    out: list[Judgment] = []
    for judgment in judgments:
        claim = by_id.get(judgment.claim_id)
        if claim is None or judgment.verdict == "unverifiable":
            out.append(judgment)
            continue
        for step in ("number", "dependency", "conflict"):
            if judgment.verdict == "unverifiable":
                break
            if step == "number":
                done = number_check(claim, judgment)
            elif step == "dependency":
                done = dependency_check(claim, judgment, deps)
            else:
                done = conflict_check(claim, judgment, evidence)
            if done:
                result, judgment = done
                judgment = judgment.model_copy(update={"checks": [*judgment.checks, result]})
        out.append(judgment)
    return out


def changed_count(judgments: Sequence[Judgment]) -> int:
    """How many verdicts code checks changed (for the events)."""
    return sum(any(c.status == "changed" for c in j.checks) for j in judgments)
