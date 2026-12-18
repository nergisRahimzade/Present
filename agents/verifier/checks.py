"""Layer 4: code checks that can override the judge.

- Quote check: the quote must appear in its chunk (rapidfuzz partial ratio >= 90).
  The retry and the unverifiable verdict live in judge.judge_with_quote_check.
- Number check: the numbers in a supported claim must appear in its quote.
- README vs code: a tech claim is checked against the dependency files
  (requirements.txt, pyproject.toml, package.json), not only the README.
- Cross-source conflicts (mismatch from two sources' values): not built yet.

apply_code_checks() runs the number and README vs code checks after the judge.

Checks are plain functions with no LLM calls, so they're fast and testable.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz

from .models import CheckResult, Chunk, Claim, Judgment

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


# --- Number check -----------------------------------------------------------------

# "one" is left out: "the one tool you need" is not a count.
_WORD_NUMBERS = {
    "zero": "0",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
}
_WORD_NUMBER = re.compile(r"\b(" + "|".join(_WORD_NUMBERS) + r")\b", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    """Numbers in a text, normalized: "1,000" -> "1000", "three" -> "3". Units are ignored."""
    found = {n.replace(",", "") for n in _NUMBER.findall(text)}
    found |= {_WORD_NUMBERS[w.lower()] for w in _WORD_NUMBER.findall(text)}
    return found


def number_check(claim: Claim, judgment: Judgment) -> tuple[CheckResult, Judgment] | None:
    """A supported claim's numbers must all be in its quote.

    Different numbers in the quote make it contradicted; a quote with no numbers
    doesn't back the number, so the claim becomes not_enough_info. Returns None
    when there's nothing to check (not supported, or no numbers in the claim).
    """
    claimed = numbers_in(claim.text)
    if judgment.verdict != "supported" or not claimed:
        return None
    quoted = numbers_in(judgment.quote)
    missing = sorted(claimed - quoted)
    if not missing:
        detail = f"{', '.join(sorted(claimed))} found in the quote"
        return CheckResult(name="number", result="pass", detail=detail), judgment
    if quoted:
        detail = f"claim says {', '.join(missing)}, source says {', '.join(sorted(quoted))}"
        verdict = "contradicted"
    else:
        detail = f"the quote doesn't state {', '.join(missing)}"
        verdict = "not_enough_info"
    check = CheckResult(name="number", result="fail", detail=detail)
    return check, judgment.model_copy(
        update={"verdict": verdict, "reasoning": f"Number check: {detail}."}
    )


# --- README vs code check ------------------------------------------------------------

DEPENDENCY_FILES = {"requirements.txt": "py", "pyproject.toml": "py", "package.json": "js"}

# Technologies a pitch may name, the packages that prove them, by ecosystem.
# A tech is only judged when the repo has a dependency file of its ecosystem, so a
# Python-only repo is never failed for "built with React".
_TECH: list[tuple[str, str, dict[str, set[str]]]] = [
    # (regex in the claim, package to report, {ecosystem: packages that prove it})
    (r"fast ?api", "fastapi", {"py": {"fastapi"}}),
    (r"flask", "flask", {"py": {"flask"}}),
    (r"django", "django", {"py": {"django"}}),
    (r"lang ?chain", "langchain", {"py": {"langchain*"}, "js": {"langchain", "@langchain/*"}}),
    (r"lang ?graph", "langgraph", {"py": {"langgraph"}, "js": {"@langchain/langgraph"}}),
    (r"llama ?index", "llama-index", {"py": {"llama-index*"}, "js": {"llamaindex"}}),
    (r"uagents|fetch\.ai|agentverse", "uagents", {"py": {"uagents*", "fetch-hackkit"}}),
    (r"numpy", "numpy", {"py": {"numpy"}}),
    (r"pandas", "pandas", {"py": {"pandas"}}),
    (r"py ?torch", "torch", {"py": {"torch"}}),
    (r"tensor ?flow", "tensorflow", {"py": {"tensorflow*"}, "js": {"@tensorflow/*"}}),
    (r"scikit-learn|sklearn", "scikit-learn", {"py": {"scikit-learn"}}),
    (r"hugging ?face|transformers", "transformers", {"py": {"transformers"}}),
    (r"openai|gpt-?\d", "openai", {"py": {"openai"}, "js": {"openai"}}),
    (r"anthropic|claude", "anthropic", {"py": {"anthropic"}, "js": {"@anthropic-ai/sdk"}}),
    (r"streamlit", "streamlit", {"py": {"streamlit"}}),
    (r"gradio", "gradio", {"py": {"gradio"}}),
    (r"pydantic", "pydantic", {"py": {"pydantic"}}),
    (r"sqlalchemy", "sqlalchemy", {"py": {"sqlalchemy"}}),
    (r"postgres(?:ql)?", "psycopg", {"py": {"psycopg*", "asyncpg"}, "js": {"pg", "postgres"}}),
    (r"mongo(?:db)?", "pymongo", {"py": {"pymongo", "motor"}, "js": {"mongodb", "mongoose"}}),
    (r"redis", "redis", {"py": {"redis"}, "js": {"redis", "ioredis"}}),
    (r"supabase", "supabase", {"py": {"supabase"}, "js": {"@supabase/supabase-js"}}),
    (r"firebase", "firebase", {"py": {"firebase-admin"}, "js": {"firebase", "firebase-admin"}}),
    (r"stripe", "stripe", {"py": {"stripe"}, "js": {"stripe", "@stripe/*"}}),
    (r"playwright", "playwright", {"py": {"playwright"}, "js": {"playwright", "@playwright/*"}}),
    (r"react", "react", {"js": {"react"}}),
    (r"next\.?js", "next", {"js": {"next"}}),
    (r"vue", "vue", {"js": {"vue"}}),
    (r"svelte", "svelte", {"js": {"svelte", "@sveltejs/*"}}),
    (r"angular", "@angular/core", {"js": {"@angular/core"}}),
    (r"vite", "vite", {"js": {"vite"}}),
    (r"tailwind", "tailwindcss", {"js": {"tailwindcss", "@tailwindcss/*"}}),
    (r"express", "express", {"js": {"express"}}),
    (r"typescript", "typescript", {"js": {"typescript"}}),
    (r"three\.?js", "three", {"js": {"three"}}),
    (r"socket\.?io", "socket.io", {"js": {"socket.io", "socket.io-client"}}),
]


def _norm_package(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def _dependency_file(chunk: Chunk) -> str | None:
    """requirements.txt / pyproject.toml / package.json if the chunk is one, else None."""
    base = chunk.url.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1].lower()
    if base in DEPENDENCY_FILES:
        return base
    first = chunk.text.lstrip().split("\n", 1)[0].strip()  # the scraper adds "[name]"
    return first[1:-1] if first.startswith("[") and first[1:-1] in DEPENDENCY_FILES else None


def _packages_in(file: str, text: str) -> set[str]:
    """Package names declared in a dependency file (or one chunk of it)."""
    if file == "requirements.txt":
        names = set()
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
            if match and not line.startswith(("-", "[")):
                names.add(match.group(0))
        return {_norm_package(n) for n in names}
    if file == "package.json":
        body = text.split("\n", 1)[1] if text.lstrip().startswith("[package.json]") else text
        try:
            data = json.loads(body)
            names = {
                n
                for key in ("dependencies", "devDependencies", "peerDependencies")
                for n in data.get(key, {})
            }
        except (json.JSONDecodeError, AttributeError):  # a chunk of a long file
            names = set(re.findall(r'"(@?[\w.-]+(?:/[\w.-]+)?)"\s*:\s*"[\^~<>=*\d]', text))
        return {_norm_package(n) for n in names}
    return _pyproject_packages(text)


_REQUIREMENT = re.compile(r"""["']([A-Za-z0-9][A-Za-z0-9._-]*)""")


def _pyproject_packages(text: str) -> set[str]:
    """Packages in pyproject.toml dependency lists and dependency sections only.

    Reads `dependencies = [...]` (PEP 621), arrays in [project.optional-dependencies]
    and [dependency-groups], and `name = "..."` keys in Poetry's dependency
    sections. Other quoted strings (project name, version, description) are skipped.
    """
    names: set[str] = set()
    section, depth = "", 0
    for line in text.splitlines():
        bare = re.sub(r"\"[^\"]*\"|'[^']*'", '""', line)  # brackets inside strings don't count
        if depth == 0:
            header = re.match(r"\s*\[([^\]]+)\]\s*$", line)
            if header:
                section = header.group(1)
                continue
            dep_section = "dependencies" in section or section == "dependency-groups"
            array = re.match(r"\s*([\w.-]+)\s*=\s*\[", line)
            if array and (array.group(1) == "dependencies" or dep_section):
                depth = bare.count("[") - bare.count("]")
                names.update(_REQUIREMENT.findall(line[array.end() - 1 :]))
                continue
            key = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*=", line)
            if key and "dependencies" in section:  # Poetry: fastapi = "^0.110"
                names.add(key.group(1))
        else:
            names.update(_REQUIREMENT.findall(line))
            depth += bare.count("[") - bare.count("]")
    return {_norm_package(n) for n in names} - {"python"}


def _matches(package: str, patterns: set[str]) -> bool:
    return any(package.startswith(p[:-1]) if p.endswith("*") else package == p for p in patterns)


@dataclass
class _Dependencies:
    files: dict[str, list[str]]  # ecosystem -> dependency files found
    packages: dict[str, dict[str, tuple[str, Chunk]]]  # ecosystem -> package -> (file, chunk)


def dependencies(chunks: Sequence[Chunk]) -> _Dependencies:
    """Every package declared in the job's dependency-file chunks."""
    deps = _Dependencies(files={}, packages={})
    for chunk in chunks:
        file = _dependency_file(chunk)
        if file is None:
            continue
        eco = DEPENDENCY_FILES[file]
        if file not in deps.files.setdefault(eco, []):
            deps.files[eco].append(file)
        for package in _packages_in(file, chunk.text):
            deps.packages.setdefault(eco, {}).setdefault(package, (file, chunk))
    return deps


def _line_with(chunk: Chunk, package: str) -> str:
    """The dependency line that names the package, copied exactly from the chunk."""
    for line in chunk.text.splitlines():
        if re.search(
            rf"(?<![\w-]){re.escape(package)}(?![\w-])", line.replace("_", "-"), re.IGNORECASE
        ):
            return line.strip().rstrip(",")
    return package


def readme_vs_code(claim: Claim, deps: _Dependencies) -> list[tuple[CheckResult, Chunk | None]]:
    """One readme_vs_code result per technology the tech claim names.

    Returns [] when the claim isn't tech, names no known technology, or the repo
    has no dependency file of that technology's ecosystem. Each pass comes with the
    dependency chunk that proves it.
    """
    if claim.type != "tech" or not deps.files:
        return []
    text = claim.text.lower()
    results: list[tuple[CheckResult, Chunk | None]] = []
    named: set[str] = set()

    for pattern, label, by_eco in _TECH:
        if not re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", text):
            continue
        ecos = [eco for eco in by_eco if eco in deps.files]
        if not ecos:
            continue  # no dependency file that could list it: can't judge
        named.add(label)
        found = [
            (package, *deps.packages[eco][package])
            for eco in ecos
            for package in deps.packages.get(eco, {})
            if _matches(package, by_eco[eco])
        ]
        if found:
            package, file, chunk = found[0]
            results.append(
                (
                    CheckResult(name="readme_vs_code", result="pass", package=package, file=file),
                    chunk,
                )
            )
        else:
            searched = [f for eco in ecos for f in deps.files[eco]]
            detail = f"{label} is not in {', '.join(searched)}"
            check = CheckResult(
                name="readme_vs_code",
                result="fail",
                detail=detail,
                package=label,
                searched=searched,
            )
            results.append((check, None))

    # A declared package named directly in the claim ("uses rapidfuzz") also proves it.
    for packages in deps.packages.values():
        for package, (file, chunk) in packages.items():
            if package not in named and re.search(
                rf"(?<![\w-]){re.escape(package)}(?![\w-])", text
            ):
                check = CheckResult(
                    name="readme_vs_code", result="pass", package=package, file=file
                )
                results.append((check, chunk))
                named.add(package)
    return results


def apply_code_checks(
    claims: Sequence[Claim], judgments: Sequence[Judgment], chunks: Sequence[Chunk]
) -> list[Judgment]:
    """Run the number and README vs code checks after the judge; they can override it.

    - number fail: supported -> contradicted or not_enough_info (see number_check).
    - readme_vs_code fail on a supported claim -> mismatch: the README says it,
      the dependency files don't.
    - readme_vs_code pass on a not_enough_info or unverifiable claim -> supported,
      quoting the dependency line.
    """
    by_id = {c.claim_id: c for c in claims}
    deps = dependencies(chunks)
    out: list[Judgment] = []
    for judgment in judgments:
        claim = by_id.get(judgment.claim_id)
        if claim is None:
            out.append(judgment)
            continue

        numbers = number_check(claim, judgment)
        if numbers:
            check, judgment = numbers
            judgment = judgment.model_copy(update={"checks": [*judgment.checks, check]})

        code = readme_vs_code(claim, deps)
        if code:
            checks = [*judgment.checks, *(c for c, _ in code)]
            update: dict = {"checks": checks}
            failed = [c for c, _ in code if not c.passed]
            if failed and judgment.verdict == "supported":
                update["verdict"] = "mismatch"
                update["reasoning"] = f"README vs code: {failed[0].detail}."
            elif not failed and judgment.verdict in ("not_enough_info", "unverifiable"):
                first, chunk = code[0]
                assert chunk is not None and first.package is not None
                update.update(
                    verdict="supported",
                    quote=_line_with(chunk, first.package),
                    chunk_id=chunk.chunk_id,
                    reasoning=f"README vs code: {first.package} is declared in {first.file}.",
                )
            judgment = judgment.model_copy(update=update)
        out.append(judgment)
    return out
