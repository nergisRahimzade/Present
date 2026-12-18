"""Layer 4: dependency check (spec §8.3), conflict check (§8.4), order and precedence (§8.5)."""

from agents.verifier.checks import apply_code_checks, conflict_check, dependency_check
from agents.verifier.deps import dependencies, packages_in, pyproject_packages
from agents.verifier.models import Chunk, Claim, Conflict, Judgment
from fake_llm import tech

REPO = "https://github.com/x/y"
README = Chunk(chunk_id="r1", url=f"{REPO}#readme", text="Built with FastAPI and React.")
REQS = Chunk(chunk_id="d1", url=f"{REPO}/blob/main/requirements.txt", text="flask==3.0\nopenai")
PKG = Chunk(
    chunk_id="d2",
    url=f"{REPO}/blob/main/package.json",
    text='[package.json]\n{"dependencies": {"react": "^18.2.0"}, "devDependencies": {"vite": "5"}}',
)
DEPS = dependencies([README, REQS, PKG])


def judged(verdict: str, quote: str = "", chunk_id: str | None = None) -> Judgment:
    return Judgment(
        claim_id="c1",
        verdict=verdict,
        judge_verdict=verdict if verdict != "unverifiable" else None,
        quote=quote,
        chunk_id=chunk_id,
    )


def test_react_in_package_json_upgrades_not_enough_info_to_supported() -> None:
    check, out = dependency_check(
        tech("c1", "Built with React", "react"), judged("not_enough_info"), DEPS
    )
    assert (out.verdict, out.quote, out.chunk_id) == ("supported", '"react": "^18.2.0"}', "d2") or (
        out.verdict == "supported" and "react" in out.quote and out.chunk_id == "d2"
    )
    assert (check.name, check.status, check.result, check.package, check.file) == (
        "readme_vs_code", "changed", "pass", "react", "package.json",
    )  # fmt: skip


def test_supported_and_found_passes() -> None:
    check, out = dependency_check(
        tech("c1", "Uses React", "react"), judged("supported", "x", "r1"), DEPS
    )
    assert (out.verdict, check.status) == ("supported", "pass")


def test_fastapi_not_in_requirements_stays_not_enough_info() -> None:
    check, out = dependency_check(
        tech("c1", "Built with FastAPI", "fastapi"), judged("not_enough_info"), DEPS
    )
    assert (out.verdict, check.status, check.searched) == (
        "not_enough_info",
        "fail",
        ["requirements.txt"],
    )


def test_readme_supported_fastapi_becomes_mismatch_with_conflict() -> None:
    check, out = dependency_check(
        tech("c1", "Built with FastAPI", "fastapi"),
        judged("supported", "Built with FastAPI", "r1"),
        DEPS,
    )
    assert (out.verdict, check.status, check.result) == ("mismatch", "changed", "fail")
    assert out.conflict == Conflict(
        quote_a="Built with FastAPI", chunk_a="r1", quote_b="not found in requirements.txt"
    )


def test_unknown_entity_is_skipped_and_known_package_name_is_found() -> None:
    check, out = dependency_check(
        tech("c1", "Hosted on AWS", "aws"), judged("supported", "x", "r1"), DEPS
    )
    assert (out.verdict, check.status, check.result) == ("supported", "skipped", "skipped")
    check, _ = dependency_check(
        tech("c1", "Uses openai", "openai"), judged("supported", "x", "r1"), DEPS
    )
    assert check.status == "pass"


def test_no_dependency_files_is_skipped() -> None:
    check, out = dependency_check(
        tech("c1", "Built with FastAPI", "fastapi"),
        judged("supported", "x", "r1"),
        dependencies([README]),
    )
    assert (out.verdict, check.status) == ("supported", "skipped")


def test_contradicted_and_unverifiable_are_not_changed() -> None:
    for verdict in ("contradicted", "unverifiable"):
        check, out = dependency_check(
            tech("c1", "Built with React", "react"), judged(verdict), DEPS
        )
        assert (out.verdict, check.status) == (verdict, "skipped")


def test_entity_missing_falls_back_to_the_claim_text() -> None:
    check, _ = dependency_check(
        tech("c1", "The UI uses Next.js", None), judged("supported", "x", "r1"), DEPS
    )
    assert check.status == "changed"  # next.js is not in package.json -> mismatch


def test_python_only_repo_is_not_judged_on_js_tech() -> None:
    deps = dependencies([README, REQS])
    check, out = dependency_check(
        tech("c1", "Built with React", "react"), judged("supported", "x", "r1"), deps
    )
    assert (out.verdict, check.status) == ("supported", "skipped")


def test_dependency_parsers() -> None:
    assert packages_in("requirements.txt", "Flask==3\n# comment\n-r base.txt\npsycopg[binary]") == {
        "flask", "psycopg",
    }  # fmt: skip
    toml = '[project]\nname = "demo"\ndependencies = [\n  "fastapi>=0.1",\n  "uagents",\n]\n'
    assert pyproject_packages(toml) == {"fastapi", "uagents"}
    poetry = '[tool.poetry.dependencies]\npython = "^3.11"\ndjango = "^5"\n'
    assert pyproject_packages(poetry) == {"django"}


# --- conflict check -----------------------------------------------------------------

SITE = Chunk(chunk_id="s1", url="https://studybuddy.app", text="Our model scores 91% accuracy.")
README2 = Chunk(chunk_id="r2", url=f"{REPO}#readme", text="The model reached 87% accuracy.")
SAME_URL = Chunk(chunk_id="r3", url=f"{REPO}#readme", text="An older run gave 80% accuracy.")
NUMERIC = Claim(claim_id="c1", sentence_id="s1", text="Reaches 87% accuracy", type="numeric")


def with_conflict(chunk_b: str, quote_b: str) -> Judgment:
    return Judgment(
        claim_id="c1", verdict="supported", judge_verdict="supported",
        quote="The model reached 87% accuracy.", chunk_id="r2",
        conflict=Conflict(quote_a="The model reached 87% accuracy.", chunk_a="r2",
                          quote_b=quote_b, chunk_b=chunk_b),
    )  # fmt: skip


def test_confirmed_conflict_becomes_mismatch() -> None:
    evidence = {"c1": [README2, SITE]}
    check, out = conflict_check(
        NUMERIC, with_conflict("s1", "Our model scores 91% accuracy."), evidence
    )
    assert (out.verdict, check.status) == ("mismatch", "changed")
    assert (out.conflict.url_a, out.conflict.url_b) == (README2.url, SITE.url)


def test_conflict_needs_different_urls_real_quotes_and_different_numbers() -> None:
    cases = [
        ({"c1": [README2, SAME_URL]}, with_conflict("r3", "An older run gave 80% accuracy.")),
        ({"c1": [README2, SITE]}, with_conflict("s1", "Our model scores 99% accuracy.")),
        ({"c1": [README2, Chunk(chunk_id="s1", url="https://b", text="It reached 87% accuracy.")]},
         with_conflict("s1", "It reached 87% accuracy.")),
    ]  # fmt: skip
    for evidence, judgment in cases:
        check, out = conflict_check(NUMERIC, judgment, evidence)
        assert (out.verdict, out.conflict, check.status) == ("supported", None, "fail")


def test_apply_runs_number_then_dependency_then_conflict_and_never_touches_unverifiable() -> None:
    claims = [
        Claim(claim_id="c1", sentence_id="s1", text="Reaches 95% accuracy", type="numeric"),
        tech("c2", "Built with FastAPI", "fastapi"),
        tech("c3", "Built with React", "react"),
    ]
    judgments = [
        Judgment(
            claim_id="c1",
            verdict="supported",
            quote="The model reached 87% accuracy.",
            chunk_id="r2",
        ),
        Judgment(claim_id="c2", verdict="unverifiable"),
        Judgment(claim_id="c3", verdict="not_enough_info"),
    ]
    out = apply_code_checks(claims, judgments, [README, REQS, PKG], {})
    assert [j.verdict for j in out] == ["contradicted", "unverifiable", "supported"]
    assert out[1].checks == []
