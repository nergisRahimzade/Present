"""Layer 4: number check and README vs code check."""

from agents.verifier.checks import (
    apply_code_checks,
    dependencies,
    number_check,
    numbers_in,
    readme_vs_code,
)
from agents.verifier.models import CheckResult, Chunk, Claim, Judgment
from fakes import CHUNKS

REQUIREMENTS = CHUNKS[2]  # k3: uagents, fastapi, uvicorn, httpx
PACKAGE_JSON = Chunk(
    chunk_id="k4",
    url="https://github.com/example/pitch/blob/main/package.json",
    text='[package.json]\n{"name": "web", "dependencies": {"react": "^18.2.0"},'
    ' "devDependencies": {"vite": "^5.0.0"}}',
)


def claim(text: str, type_: str = "tech", claim_id: str = "s1-c1") -> Claim:
    return Claim(claim_id=claim_id, sentence_id="s1", text=text, type=type_)


def judged(verdict: str, quote: str = "", chunk_id: str | None = None) -> Judgment:
    return Judgment(claim_id="s1-c1", verdict=verdict, quote=quote, chunk_id=chunk_id)


# --- numbers --------------------------------------------------------------------


def test_numbers_are_normalized_and_word_numbers_count() -> None:
    assert numbers_in("1,000 users, three agents, 90% accuracy, Python 3.11") == {
        "1000",
        "3",
        "90",
        "3.11",
    }
    assert numbers_in("the one tool you need") == set()


def test_matching_numbers_pass() -> None:
    check, j = number_check(claim("Three agents", "numeric"), judged("supported", "3 agents"))
    assert check.passed and j.verdict == "supported"


def test_different_number_in_the_quote_contradicts() -> None:
    check, j = number_check(
        claim("Catches 90% of invented numbers", "numeric"),
        judged("supported", "In our tests it caught 72% of invented numbers."),
    )
    assert not check.passed
    assert j.verdict == "contradicted"
    assert check.detail == "claim says 90, source says 72"


def test_quote_without_numbers_does_not_back_the_number() -> None:
    _, j = number_check(
        claim("Catches 90% of invented numbers", "numeric"),
        judged("supported", "The verifier checks every claim."),
    )
    assert j.verdict == "not_enough_info"


def test_number_check_skips_unsupported_or_number_free_claims() -> None:
    assert number_check(claim("90% faster", "numeric"), judged("contradicted", "x")) is None
    assert number_check(claim("Fast", "feature"), judged("supported", "fast")) is None


# --- dependency files -----------------------------------------------------------


def test_reads_requirements_and_package_json() -> None:
    requirements = Chunk(
        chunk_id="r",
        url="https://github.com/o/r/blob/main/requirements.txt",
        text="[requirements.txt]\n# web\nFastAPI>=0.110  # api\nuvicorn[standard]\n-r dev.txt\n",
    )
    deps = dependencies([requirements, PACKAGE_JSON, CHUNKS[0]])

    assert deps.files == {"py": ["requirements.txt"], "js": ["package.json"]}
    assert set(deps.packages["py"]) == {"fastapi", "uvicorn"}
    assert set(deps.packages["js"]) == {"react", "vite"}


def test_package_json_chunk_that_is_not_whole_json_still_parses() -> None:
    part = Chunk(chunk_id="p", url="https://x/package.json", text='  "react": "^18.2.0",\n}')
    assert set(dependencies([part]).packages["js"]) == {"react"}


# --- README vs code -------------------------------------------------------------


def test_declared_framework_passes_with_its_file() -> None:
    [(check, chunk)] = readme_vs_code(claim("Built with FastAPI"), dependencies(CHUNKS))

    assert (check.result, check.package, check.file) == ("pass", "fastapi", "requirements.txt")
    assert chunk is REQUIREMENTS


def test_framework_missing_from_dependencies_fails() -> None:
    [(check, chunk)] = readme_vs_code(claim("Uses LangChain"), dependencies(CHUNKS))

    assert (check.result, check.package, check.searched) == (
        "fail",
        "langchain",
        ["requirements.txt"],
    )
    assert chunk is None


def test_js_tech_is_not_judged_when_there_is_no_package_json() -> None:
    # Our own repo keeps package.json in web/, which the scraper doesn't fetch.
    assert readme_vs_code(claim("Built with React"), dependencies(CHUNKS)) == []


def test_js_tech_passes_from_package_json() -> None:
    [(check, _)] = readme_vs_code(claim("Built with React"), dependencies([PACKAGE_JSON]))
    assert (check.result, check.file) == ("pass", "package.json")


def test_package_named_directly_in_the_claim_passes() -> None:
    [(check, _)] = readme_vs_code(claim("Fetches pages with httpx"), dependencies(CHUNKS))
    assert (check.result, check.package) == ("pass", "httpx")


def test_only_tech_claims_are_checked() -> None:
    assert readme_vs_code(claim("Built with FastAPI", "feature"), dependencies(CHUNKS)) == []


# --- apply_code_checks ------------------------------------------------------------


def test_readme_says_it_but_code_does_not_is_a_mismatch() -> None:
    claims = [claim("Uses LangChain")]
    [j] = apply_code_checks(claims, [judged("supported", "Uses LangChain", "k1")], CHUNKS)

    assert j.verdict == "mismatch"
    assert j.checks[-1].name == "readme_vs_code" and not j.checks[-1].passed
    assert "langchain is not in requirements.txt" in j.reasoning


def test_dependency_file_proves_a_claim_the_judge_could_not() -> None:
    [j] = apply_code_checks([claim("Built with FastAPI")], [judged("not_enough_info")], CHUNKS)

    assert (j.verdict, j.quote, j.chunk_id) == ("supported", "fastapi", "k3")
    assert j.quote in REQUIREMENTS.text


def test_number_failure_overrides_and_is_recorded() -> None:
    claims = [claim("Catches 90% of invented numbers", "numeric")]
    quote = "In our tests it caught 72% of invented numbers."
    [j] = apply_code_checks(claims, [judged("supported", quote, "k2")], CHUNKS)

    assert j.verdict == "contradicted"
    assert [(c.name, c.result) for c in j.checks] == [("number", "fail")]


def test_checks_keep_earlier_results() -> None:
    before = judged("supported", "fastapi", "k3").model_copy(
        update={"checks": [CheckResult(name="quote", result="pass")]}
    )
    [j] = apply_code_checks([claim("Built with FastAPI")], [before], CHUNKS)

    assert [c.name for c in j.checks] == ["quote", "readme_vs_code"]
    assert j.verdict == "supported"
