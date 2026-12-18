"""The 10-claim test set: its shape, and (live) the 8/10 target."""

from collections import Counter

import pytest
from agents.verifier.test_set import CASES, SOURCES, TARGET, report, run
from fake_llm import live_llm


def test_the_set_has_the_planned_mix() -> None:
    assert len(CASES) == 10
    verdicts = Counter(c.expected for c in CASES)
    assert verdicts["contradicted"] == 3
    assert sum(c.expected == "contradicted" and c.type == "numeric" for c in CASES) == 2
    assert verdicts["not_enough_info"] == 2
    assert sum(c.type == "tech" and c.expected in ("supported", "mismatch") for c in CASES) == 2
    assert verdicts["supported"] == 4  # 3 + the React tech claim


def test_sources_include_dependency_files() -> None:
    assert {s.url.rsplit("/", 1)[-1] for s in SOURCES} >= {"requirements.txt", "package.json"}


@pytest.mark.live
async def test_live_verifier_gets_at_least_eight_right() -> None:
    from agents.verifier.llm import embed

    results = await run(live_llm(), embed)
    print("\n" + report(results))
    assert sum(r.correct for r in results) >= TARGET
