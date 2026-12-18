"""Integration-side helpers for wiring the real Verifier into the pipeline.

Owned by the integration lead, NOT part of Nergis's layers in agents/verifier/.
Pure functions with no LLM and no network, so they are fully tested without a key
(tests/test_verifier_glue.py). Not wired into the agents yet: see
docs/VERIFIER_INTEGRATION.md for the plan and what still needs Nergis's OK.

- select_evidence(): temporary layer 2, deterministic, keeps later sources.
- check_numbers():   temporary number guard after the judge (units and context aware;
                     a number the quote doesn't establish is not_enough_info, never
                     contradicted).
- sentences_to_rewrite(): FixRequest.failed_claim_ids (atomic) -> sentence ids.
- sentence_badges():  worst claim verdict per sentence, for the chat reply.

Inputs may be dicts (job store rows) or objects with the same attributes (the
pydantic models in agents/verifier/models.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ---------------------------------------------------------------- shared bits


def _get(obj, key, default=None):
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


_STOP = set("""a an and are as at be been but by can for from has have in into is it its
of on or our that the their this to was we were will with you your than then they them
these those about over under more less nearly almost around approximately""".split())
_WORD = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")


def _terms(text: str) -> list[str]:
    return [w.replace(",", "") for w in _WORD.findall(text.lower()) if w not in _STOP]


# ---------------------------------------------------------------- evidence (layer 2)

EVIDENCE_CAP = 6


def select_evidence(claim_text: str, chunks: list, cap: int = EVIDENCE_CAP) -> list:
    """Pick at most `cap` chunks for one claim, deterministically.

    `chunks` must be in job-store order (the order the scraper stored them: source
    by source, then position). That order is the tie-breaker; chunk_id is not,
    because the scraper's ids come from Python's per-process salted hash().

    1. A chunk is relevant if it shares at least one term with the claim
       (numbers count as terms). Irrelevant chunks are never sent.
    2. Rank relevant chunks by BM25 score, then source order, then position.
    3. Coverage first: the best relevant chunk of every source is kept, so
       evidence that only exists in a later link (docs, demo page) is never cut
       by the cap. If more sources than `cap` have relevant chunks, the `cap`
       best of those per-source picks are kept.
    4. Remaining slots are filled with the next best relevant chunks by rank.
       With the usual 2-3 links this always includes the overall top 3.
    5. The result is returned in rank order.
    """
    from rank_bm25 import BM25Okapi

    if not chunks or cap <= 0:
        return []
    query = set(_terms(claim_text))
    docs = [_terms(_get(c, "text", "")) for c in chunks]
    if not query or not any(docs):
        return []
    scores = BM25Okapi([d or ["\0"] for d in docs]).get_scores(list(query))

    source_rank: dict[str, int] = {}
    for c in chunks:
        source_rank.setdefault(_get(c, "url", ""), len(source_rank))

    ranked = sorted(
        (i for i, d in enumerate(docs) if query & set(d)),
        key=lambda i: (-round(float(scores[i]), 9), source_rank[_get(chunks[i], "url", "")], i),
    )
    best_per_source: dict[str, int] = {}
    for i in ranked:
        best_per_source.setdefault(_get(chunks[i], "url", ""), i)

    chosen = [i for i in ranked if i in set(best_per_source.values())][:cap]
    for i in ranked:
        if len(chosen) >= cap:
            break
        if i not in chosen:
            chosen.append(i)
    order = {i: n for n, i in enumerate(ranked)}
    return [chunks[i] for i in sorted(chosen, key=order.get)]


# ---------------------------------------------------------------- numbers (layer 4 guard)

_SCALE = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mn": 1e6, "million": 1e6,
          "b": 1e9, "bn": 1e9, "billion": 1e9}
_TIME = {"ms": 1e-3, "millisecond": 1e-3, "milliseconds": 1e-3, "s": 1, "sec": 1,
         "secs": 1, "second": 1, "seconds": 1, "min": 60, "mins": 60, "minute": 60,
         "minutes": 60, "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
         "day": 86400, "days": 86400, "week": 604800, "weeks": 604800}
_LOWER = ("over", "more than", "above", "at least", "exceeding", "upwards of")
_UPPER = ("under", "less than", "below", "at most", "up to", "fewer than")
_APPROX = ("about", "around", "approximately", "roughly", "nearly", "almost", "~", "circa")

_QTY = re.compile(
    r"(?P<pre>(?:more than|less than|fewer than|at least|at most|up to|upwards of|"
    r"over|under|above|below|exceeding|about|around|approximately|roughly|nearly|"
    r"almost|circa|~)\s*)?"
    r"(?P<sign>[+−-])?(?P<cur>[$€£])?\s?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<plus>\+)?\s?"
    r"(?:(?P<scale>k|mn|m|bn|b|thousand|million|billion)\b)?\s?"
    r"(?P<unit>%|percent\b|x\b|times\b|ms\b|milliseconds?\b|secs?\b|seconds?\b|s\b|"
    r"mins?\b|minutes?\b|hrs?\b|hours?\b|h\b|days?\b|weeks?\b)?",
    re.IGNORECASE,
)
_VERSION = re.compile(r"\bv?\d+\.\d+(?:\.\d+)+\b|\bv\d+(?:\.\d+)?\b", re.IGNORECASE)


@dataclass
class Quantity:
    value: float      # in base units (seconds, plain count, percent points, currency)
    tol: float        # half a unit of the stated precision, in base units
    dim: str          # "%", "x", "time", "$", "count" or "id"
    bound: str        # eq, min/max (inclusive), gt/lt (strict), approx
    context: set      # content words right around the number
    raw: str


_CLAUSE = re.compile(r"[.;!?\n]|,(?!\d)|\b(?:and|but|while|whereas)\b", re.I)


def _context(text: str, start: int, end: int) -> set:
    # Keep a neighboring metric in another clause out of this number's context.
    before = _terms(_CLAUSE.split(text[max(0, start - 40):start])[-1])[-3:]
    after = _terms(_CLAUSE.split(text[end:end + 40])[0])[:3]
    # crude stem (first 5 letters) so "responds" and "response" count as one word
    return {w[:5] for w in before + after if not w[0].isdigit()}


def quantities(text: str) -> list[Quantity]:
    """Numbers with their unit, scale, qualifier and the words around them.
    Years (1900-2100 with no unit) and version strings are identifiers ("id")."""
    out: list[Quantity] = []
    versions = [m.span() for m in _VERSION.finditer(text)]
    for m in _QTY.finditer(text):
        if any(a <= m.start("num") < b for a, b in versions):
            continue
        num = m.group("num").replace(",", "")
        value = float(num) * (-1 if m.group("sign") in ("-", "−") else 1)
        decimals = len(num.split(".")[1]) if "." in num else 0
        step = 10 ** -decimals
        scale = _SCALE.get((m.group("scale") or "").lower(), 1)
        unit = (m.group("unit") or "").lower()
        pre = (m.group("pre") or "").strip().lower()
        if m.group("cur"):
            dim = "$" + m.group("cur")
        elif unit in ("%", "percent"):
            dim = "%"
        elif unit in ("x", "times"):
            dim = "x"
        elif unit in _TIME:
            dim, scale = "time", scale * _TIME[unit]
        elif scale == 1 and decimals == 0 and 1900 <= value <= 2100:
            dim = "id"
        else:
            dim = "count"
        bound = ("min" if pre in ("at least", "upwards of") or m.group("plus") else
                 "gt" if pre in _LOWER else
                 "max" if pre in ("at most", "up to") else
                 "lt" if pre in _UPPER else "approx" if pre in _APPROX else "eq")
        out.append(Quantity(value * scale, step * scale / 2, dim, bound,
                            _context(text, m.start(), m.end()), m.group(0).strip()))
    for a, b in versions:
        out.append(Quantity(0, 0, "id", "eq", _context(text, a, b), text[a:b].lower()))
    return out


def _interval(q: Quantity, *, claim: bool):
    """Endpoints and inclusivity. A rounded claim can use more precise evidence."""
    v = q.value
    if q.bound in ("gt", "min"):
        return v, float("inf"), q.bound == "min", False
    if q.bound in ("lt", "max"):
        return -float("inf"), v, False, q.bound == "max"
    if q.bound == "approx":
        radius = abs(v) * 0.1
        return v - radius, v + radius, True, True
    if claim and q.bound == "eq":
        return v - q.tol, v + q.tol, False, False
    return v, v, True, True


def _compare(claim: Quantity, evidence: Quantity) -> str:
    if claim.dim == "id":
        same = claim.raw.lower().lstrip("v") == evidence.raw.lower().lstrip("v")
        return "supported" if same else "not_enough_info"

    # Only a more precise point measurement can justify rounding. Never
    # expand a source bound into an exact measurement at its endpoint.
    rounded = evidence.bound == "eq" and evidence.tol < claim.tol
    lo, hi, left, right = _interval(claim, claim=rounded)
    a, b, include_a, include_b = _interval(evidence, claim=False)
    inside_left = a > lo or (a == lo and (left or not include_a))
    inside_right = b < hi or (b == hi and (right or not include_b))
    if inside_left and inside_right:
        return "supported"
    if (b < lo or a > hi or (b == lo and not (include_b and left))
            or (a == hi and not (include_a and right))):
        return "contradicted"
    return "not_enough_info"


def check_numbers(claim_text: str, quote: str) -> dict:
    """Do the claim's numbers hold up against the judge's quote?

    For each number in the claim, look in the quote for numbers of the same
    dimension (%, x, time, a currency, a plain count, an identifier such as a
    year or version):
    - one matches (same value within the claim's stated precision, or inside
      the bound "over 1,000" / "up to 5 s" / "about 90%")  -> supported;
    - none of that dimension, or only ones about something else (no shared
      context word)                                         -> not_enough_info;
    - one of that dimension about the same thing, with a value the claim
      doesn't allow                                         -> contradicted.
    The result: contradicted if any number is contradicted, else
    not_enough_info if any is, else supported. Claims with no numbers pass.

    Returns {"name": "numbers", "passed", "verdict", "detail"} (the CheckResult
    fields, plus the verdict the adapter should apply to a `supported` judgment).
    """
    claim_qs = quantities(claim_text)
    if not claim_qs:
        return {"name": "numbers", "passed": True, "verdict": "supported",
                "detail": "no numbers in the claim"}
    quote_qs = quantities(quote or "")
    worst, notes = "supported", []
    for c in claim_qs:
        same_dim = [q for q in quote_qs if q.dim == c.dim]
        about_same = [q for q in same_dim if not c.context or not q.context
                      or c.context & q.context]
        outcomes = {_compare(c, q) for q in about_same}
        if "supported" in outcomes:
            continue
        if not outcomes or "not_enough_info" in outcomes:
            verdict = "not_enough_info"
            notes.append(f"'{c.raw}': the quote doesn't establish this number")
        else:
            verdict = "contradicted"
            notes.append(f"'{c.raw}' vs '{about_same[0].raw}' in the quote")
        if verdict == "contradicted" or worst == "supported":
            worst = verdict
    return {"name": "numbers", "passed": worst == "supported", "verdict": worst,
            "detail": "; ".join(notes) or "every number matches the quote"}


# ---------------------------------------------------------------- fix loop and chat


def sentence_of(claim) -> str | None:
    """A claim's sentence: its sentence_id, else the s<n> prefix of an s<n>-c<m> id,
    else (old one-claim-per-sentence rows) the claim_id itself."""
    sid = _get(claim, "sentence_id")
    if sid:
        return sid
    cid = _get(claim, "claim_id") or ""
    m = re.match(r"^(s\d+)-c\d+$", cid)
    return m.group(1) if m else (cid or None)


def sentences_to_rewrite(failed_claim_ids: list[str], claims: list) -> dict[str, list]:
    """FixRequest.failed_claim_ids keeps atomic ids ("s2-c1"). Group them by sentence,
    so Pitch rewrites each sentence once with all of its failed claims as context.
    Order follows the first failed claim of each sentence. Ids with no stored claim
    fall back to their s<n> prefix and carry {"claim_id": id} only."""
    by_id = {_get(c, "claim_id"): c for c in claims}
    out: dict[str, list] = {}
    for cid in failed_claim_ids:
        claim = by_id.get(cid, {"claim_id": cid})
        sid = sentence_of(claim)
        if sid:
            out.setdefault(sid, []).append(claim)
    return out


VERDICT_ORDER = ["contradicted", "mismatch", "unverifiable", "not_enough_info", "supported"]


def worst_verdict(verdicts) -> str | None:
    vs = [v for v in verdicts if v]
    if not vs:
        return None
    return min(vs, key=lambda v: VERDICT_ORDER.index(v) if v in VERDICT_ORDER else 0)


def sentence_badges(sentences: list, claims: list) -> dict[str, str | None]:
    """Worst verdict per script sentence. Reads sentence_id, falling back to the
    old claim_id alias on either side, so old and new rows never KeyError."""
    per: dict[str, list] = {}
    for c in claims:
        per.setdefault(sentence_of(c), []).append(_get(c, "verdict"))
    out = {}
    for s in sentences:
        sid = _get(s, "sentence_id") or _get(s, "claim_id")
        out[sid] = worst_verdict(per.get(sid, []))
    return out
