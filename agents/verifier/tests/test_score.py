"""Layer 5: confidence, score, failed claims, fix loop, carry-over (spec §9)."""

from agents.verifier.models import Judgment, Sentence, VerifiedClaim, check
from agents.verifier.score import (
    carry_over,
    changed_sentences,
    confidence,
    failed_claim_ids,
    groundedness,
    next_step,
    rejected_quotes,
)


def vc(cid: str, verdict: str, sid: str = "s1", checks=()) -> VerifiedClaim:
    return VerifiedClaim(claim_id=cid, version=1, sentence_id=sid, text=cid, type="feature",
                         verdict=verdict, confidence=0.5, checks=list(checks))  # fmt: skip


def test_confidence_rules() -> None:
    assert confidence(Judgment(claim_id="c", verdict="unverifiable"), 0.9) == 0.0
    changed = Judgment(claim_id="c", verdict="contradicted", checks=[check("number", "changed")])
    assert confidence(changed, 0.9) == 0.5
    assert confidence(Judgment(claim_id="c", verdict="supported"), 0.73) == 0.86
    assert confidence(Judgment(claim_id="c", verdict="supported"), 1.4) == 1.0


def test_score_is_supported_over_all_claims() -> None:
    claims = [vc("a", "supported"), vc("b", "supported"), vc("c", "not_enough_info"),
              vc("d", "unverifiable")]  # fmt: skip
    assert groundedness(claims) == 0.5
    assert groundedness([]) == 1.0


def test_failed_claims() -> None:
    claims = [vc(v, v) for v in ("supported", "contradicted", "not_enough_info", "mismatch",
                                 "unverifiable")]  # fmt: skip
    assert failed_claim_ids(claims) == [
        "contradicted",
        "not_enough_info",
        "mismatch",
        "unverifiable",
    ]


def test_fix_loop_runs_once_and_version_2_never_asks_for_a_fix() -> None:
    assert next_step(1, ["c"]) == "fix"
    assert next_step(1, []) == "verified"
    assert next_step(2, ["c"]) == "verified"


def test_only_changed_sentences_are_reverified() -> None:
    v1 = [Sentence(sentence_id="s1", text="Same."), Sentence(sentence_id="s2", text="Old."),
          Sentence(sentence_id="s3", text="Removed.")]  # fmt: skip
    v2 = [Sentence(sentence_id="s1", text=" Same. "), Sentence(sentence_id="s2", text="New."),
          Sentence(sentence_id="s4", text="Added.")]  # fmt: skip
    assert changed_sentences(v2, v1) == ["s2", "s4"]
    previous = [
        vc("a", "supported", "s1"),
        vc("b", "contradicted", "s2"),
        vc("c", "supported", "s3"),
    ]
    assert [c.claim_id for c in carry_over(previous, v2, ["s2", "s4"])] == ["a"]


def test_rejected_quotes_outcomes() -> None:
    fail, ok = check("quote", "fail", quote="x", chunk_id="k1", score=40.0), check("quote", "pass")
    claims = [vc("a", "supported", checks=[fail, ok]), vc("b", "unverifiable", checks=[fail, fail])]
    assert [r["outcome"] for r in rejected_quotes(claims)] == [
        "accepted on retry", "rejected again", "unverifiable after retry",
    ]  # fmt: skip
