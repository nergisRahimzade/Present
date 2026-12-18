"""Layer 5: confidence, groundedness, the fix loop and incremental re-verify."""

from agents.verifier.models import CheckResult, Claim, Judgment, VerifiedClaim
from agents.verifier.retrieve import Hit
from agents.verifier.score import (
    combine,
    confidence,
    failed_sentence_ids,
    groundedness,
    merge_versions,
    rejected_quotes,
    sentences_to_verify,
)
from fakes import CHUNKS


def hit(chunk_index: int, score: float) -> Hit:
    return Hit(chunk=CHUNKS[chunk_index], score=score, bm25=score, cosine=None)


def quote_check(result: str, score: float, quote: str | None = "q") -> CheckResult:
    return CheckResult(name="quote", result=result, quote=quote, chunk_id="k1", score=score)


def verified(
    claim_id: str, verdict: str, type_: str = "feature", version: int = 1, **extra
) -> VerifiedClaim:
    return VerifiedClaim(
        claim_id=claim_id,
        sentence_id=claim_id.split("-")[0],
        version=version,
        text=claim_id,
        type=type_,
        verdict=verdict,
        confidence=0.5,
        **extra,
    )


# --- confidence -------------------------------------------------------------------


def test_exact_quote_from_a_well_retrieved_chunk_is_confident() -> None:
    j = Judgment(
        claim_id="a",
        verdict="supported",
        quote="x",
        chunk_id="k1",
        checks=[quote_check("pass", 100)],
    )
    assert confidence(j, [hit(0, 1.0)]) == 0.9


def test_rejected_quote_lowers_confidence_and_code_checks_raise_it() -> None:
    base = Judgment(claim_id="a", verdict="supported", quote="x", chunk_id="k1")
    retried = base.model_copy(update={"checks": [quote_check("fail", 40), quote_check("pass", 95)]})
    with_code = retried.model_copy(
        update={"checks": [*retried.checks, CheckResult(name="number", result="pass")]}
    )
    assert confidence(retried, [hit(0, 0.5)]) < confidence(base, [hit(0, 0.5)])
    assert confidence(with_code, [hit(0, 0.5)]) == confidence(retried, [hit(0, 0.5)]) + 0.1


def test_not_enough_info_is_surer_when_nothing_matched() -> None:
    j = Judgment(claim_id="a", verdict="not_enough_info")
    assert confidence(j, [hit(0, 0.1)]) > confidence(j, [hit(0, 0.9)])


def test_unverifiable_is_always_low() -> None:
    assert confidence(Judgment(claim_id="a", verdict="unverifiable"), [hit(0, 1.0)]) == 0.2


def test_combine_keeps_claim_order_and_fields() -> None:
    claims = [
        Claim(claim_id="s1-c1", sentence_id="s1", text="A", type="tech"),
        Claim(claim_id="s2-c1", sentence_id="s2", text="B", type="numeric"),
    ]
    judgments = [
        Judgment(claim_id="s2-c1", verdict="not_enough_info"),
        Judgment(claim_id="s1-c1", verdict="supported", quote="A", chunk_id="k1"),
    ]
    out = combine(claims, judgments, {"s1-c1": [hit(0, 0.8)]}, version=2)

    assert [(c.claim_id, c.sentence_id, c.type, c.verdict, c.version) for c in out] == [
        ("s1-c1", "s1", "tech", "supported", 2),
        ("s2-c1", "s2", "numeric", "not_enough_info", 2),
    ]


# --- groundedness and the fix loop ------------------------------------------------------


def test_groundedness_is_the_share_of_supported_claims() -> None:
    claims = [
        verified("s1-c1", "supported"),
        verified("s1-c2", "contradicted"),
        verified("s2-c1", "supported"),
        verified("s3-c1", "not_enough_info"),
    ]
    assert groundedness(claims) == 0.5
    assert failed_sentence_ids(claims) == ["s1", "s3"]


def test_unsettled_opinions_do_not_count_or_get_sent_back() -> None:
    claims = [
        verified("s1-c1", "supported"),
        verified("s2-c1", "not_enough_info", "qualitative"),  # "judges will love it"
        verified("s3-c1", "contradicted", "qualitative"),  # a source says otherwise
    ]
    assert groundedness(claims) == 0.5
    assert failed_sentence_ids(claims) == ["s3"]


def test_nothing_countable_scores_zero() -> None:
    assert groundedness([verified("s1-c1", "not_enough_info", "qualitative")]) == 0.0
    assert groundedness([]) == 0.0


def test_version_two_only_reverifies_rewritten_sentences_still_in_the_script() -> None:
    assert sentences_to_verify(["s1", "s2", "s3"], 1) == ["s1", "s2", "s3"]
    assert sentences_to_verify(["s1", "s3"], 2, rewritten=["s2", "s3"]) == ["s3"]


def test_merge_keeps_unchanged_sentences_and_replaces_rewritten_ones() -> None:
    v1 = [
        verified("s1-c1", "supported"),
        verified("s2-c1", "contradicted"),
        verified("s2-c2", "supported"),
        verified("s3-c1", "not_enough_info"),
    ]
    v2 = [verified("s2-c1", "supported", version=2)]  # s2 rewritten into one claim
    merged = merge_versions(v1, v2, ["s1", "s2"])  # s3 was dropped

    assert [(c.claim_id, c.version) for c in merged] == [("s1-c1", 1), ("s2-c1", 2)]
    assert groundedness(merged) == 1.0


# --- rejected quotes ------------------------------------------------------------------------


def test_rejected_quotes_report_what_happened_next() -> None:
    claims = [
        verified("s1-c1", "supported", checks=[quote_check("fail", 41), quote_check("pass", 100)]),
        verified(
            "s2-c1",
            "not_enough_info",
            checks=[quote_check("fail", 30), quote_check("pass", 100, quote=None)],
        ),
        verified(
            "s3-c1", "unverifiable", checks=[quote_check("fail", 50), quote_check("fail", 60)]
        ),
        verified("s4-c1", "supported", checks=[quote_check("pass", 100)]),
    ]
    out = rejected_quotes(claims)

    assert [(r["claim_id"], r["match_score"], r["outcome"]) for r in out] == [
        ("s1-c1", 41, "accepted on retry"),
        ("s2-c1", 30, "not_enough_info on retry"),
        ("s3-c1", 50, "rejected again"),
        ("s3-c1", 60, "unverifiable after retry"),
    ]
    assert out[0]["quote"] == "q" and out[0]["chunk_id"] == "k1"
