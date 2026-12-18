"""Dependency files and the tech alias map, for the dependency check (VERIFIER_SPEC §8.3).

Pure functions: parse requirements.txt / pyproject.toml / package.json chunks into
package names, and look a tech claim's entity up in them.

The alias map is per ecosystem (py / js): a technology is only judged when the
job has a dependency file of an ecosystem that could list it, so a Python-only
repo is never called a mismatch for "built with React" (its package.json may sit
in a folder the scraper didn't read).
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from .models import Chunk

DEPENDENCY_FILES = {"requirements.txt": "py", "pyproject.toml": "py", "package.json": "js"}

# entity -> {ecosystem: package names that prove it}; "x*" matches a prefix.
ALIASES: dict[str, dict[str, set[str]]] = {
    "react": {"js": {"react", "react-dom"}},
    "next.js": {"js": {"next"}},
    "vue": {"js": {"vue"}},
    "svelte": {"js": {"svelte", "@sveltejs/*"}},
    "angular": {"js": {"@angular/core"}},
    "tailwind": {"js": {"tailwindcss", "@tailwindcss/*"}},
    "vite": {"js": {"vite"}},
    "express": {"js": {"express"}},
    "typescript": {"js": {"typescript"}},
    "three.js": {"js": {"three"}},
    "socket.io": {"js": {"socket.io", "socket.io-client"}},
    "fastapi": {"py": {"fastapi"}},
    "flask": {"py": {"flask"}},
    "django": {"py": {"django"}},
    "streamlit": {"py": {"streamlit"}},
    "gradio": {"py": {"gradio"}},
    "pydantic": {"py": {"pydantic"}},
    "sqlalchemy": {"py": {"sqlalchemy"}},
    "numpy": {"py": {"numpy"}},
    "pandas": {"py": {"pandas"}},
    "pytorch": {"py": {"torch"}},
    "tensorflow": {"py": {"tensorflow*"}, "js": {"@tensorflow/*"}},
    "scikit-learn": {"py": {"scikit-learn"}},
    "transformers": {"py": {"transformers"}},
    "mongodb": {"py": {"pymongo", "motor"}, "js": {"mongodb", "mongoose"}},
    "postgres": {"py": {"psycopg2", "psycopg2-binary", "psycopg*", "asyncpg"}, "js": {"pg"}},
    "redis": {"py": {"redis"}, "js": {"redis", "ioredis"}},
    "supabase": {"py": {"supabase"}, "js": {"@supabase/supabase-js"}},
    "firebase": {"py": {"firebase-admin"}, "js": {"firebase", "firebase-admin"}},
    "stripe": {"py": {"stripe"}, "js": {"stripe", "@stripe/*"}},
    "playwright": {"py": {"playwright"}, "js": {"playwright", "@playwright/*"}},
    "openai": {"py": {"openai"}, "js": {"openai"}},
    "anthropic": {"py": {"anthropic"}, "js": {"@anthropic-ai/sdk"}},
    "gemini": {
        "py": {"google-generativeai", "google-genai"},
        "js": {"@google/generative-ai", "@google/genai"},
    },
    "langchain": {"py": {"langchain*"}, "js": {"langchain", "@langchain/*"}},
    "langgraph": {"py": {"langgraph"}, "js": {"@langchain/langgraph"}},
    "llamaindex": {"py": {"llama-index*"}, "js": {"llamaindex"}},
    "uagents": {"py": {"uagents*", "fetch-hackkit"}},
}

# Other spellings of an entity, and the regex used when a tech claim has no entity.
_SPELLINGS = {
    "nextjs": "next.js",
    "next": "next.js",
    "reactjs": "react",
    "react.js": "react",
    "vue.js": "vue",
    "vuejs": "vue",
    "tailwindcss": "tailwind",
    "mongo": "mongodb",
    "postgresql": "postgres",
    "psql": "postgres",
    "torch": "pytorch",
    "sklearn": "scikit-learn",
    "hugging face": "transformers",
    "huggingface": "transformers",
    "gpt": "openai",
    "chatgpt": "openai",
    "claude": "anthropic",
    "google gemini": "gemini",
    "llama index": "llamaindex",
    "llama-index": "llamaindex",
    "fetch.ai": "uagents",
    "agentverse": "uagents",
    "uagent": "uagents",
    "threejs": "three.js",
}
_TEXT_PATTERNS = [
    (r"fast ?api", "fastapi"), (r"next\.?js", "next.js"), (r"react", "react"),
    (r"vue", "vue"), (r"svelte", "svelte"), (r"angular", "angular"), (r"tailwind", "tailwind"),
    (r"vite", "vite"), (r"express", "express"), (r"typescript", "typescript"),
    (r"flask", "flask"), (r"django", "django"), (r"streamlit", "streamlit"),
    (r"gradio", "gradio"), (r"pydantic", "pydantic"), (r"sqlalchemy", "sqlalchemy"),
    (r"numpy", "numpy"), (r"pandas", "pandas"), (r"py ?torch", "pytorch"),
    (r"tensor ?flow", "tensorflow"), (r"scikit-learn|sklearn", "scikit-learn"),
    (r"mongo(?:db)?", "mongodb"), (r"postgres(?:ql)?", "postgres"), (r"redis", "redis"),
    (r"supabase", "supabase"), (r"firebase", "firebase"), (r"stripe", "stripe"),
    (r"openai|gpt-?\d", "openai"), (r"anthropic|claude", "anthropic"), (r"gemini", "gemini"),
    (r"lang ?graph", "langgraph"), (r"lang ?chain", "langchain"),
    (r"llama ?index", "llamaindex"), (r"uagents|fetch\.ai|agentverse", "uagents"),
]  # fmt: skip


def normalize_entity(entity: str | None) -> str | None:
    if not entity:
        return None
    name = " ".join(entity.strip().lower().split())
    return _SPELLINGS.get(name, name) or None


def entity_in_text(text: str) -> str | None:
    """The first known technology a claim names, for tech claims with no entity."""
    lower = text.lower()
    for pattern, entity in _TEXT_PATTERNS:
        if re.search(rf"(?<![\w-])(?:{pattern})(?![\w-])", lower):
            return entity
    return None


# --- Parsing dependency files --------------------------------------------------------


def norm_package(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def dependency_file(chunk: Chunk) -> str | None:
    """requirements.txt / pyproject.toml / package.json if the chunk is one, else None."""
    base = chunk.url.split("?")[0].split("#")[0].rstrip("/").rsplit("/", 1)[-1].lower()
    if base in DEPENDENCY_FILES:
        return base
    first = chunk.text.lstrip().split("\n", 1)[0].strip()  # the scraper adds "[name]"
    return first[1:-1] if first.startswith("[") and first[1:-1] in DEPENDENCY_FILES else None


def packages_in(file: str, text: str) -> set[str]:
    """Package names declared in a dependency file (or one chunk of it), lowercased."""
    if file == "requirements.txt":
        names = set()
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line)
            if match and not line.startswith(("-", "[")):
                names.add(match.group(0))
        return {norm_package(n) for n in names}
    if file == "package.json":
        body = text.split("\n", 1)[1] if text.lstrip().startswith("[package.json]") else text
        try:
            data = json.loads(body)
            names = {n for key in ("dependencies", "devDependencies") for n in data.get(key, {})}
        except (json.JSONDecodeError, AttributeError):  # a chunk of a long file, or a fragment
            names = set(re.findall(r'"(@?[\w.-]+(?:/[\w.-]+)?)"\s*:\s*"[\^~<>=*\d]', text))
        return {norm_package(n) for n in names}
    return pyproject_packages(text)


_REQUIREMENT = re.compile(r"""["']([A-Za-z0-9][A-Za-z0-9._-]*)""")


def pyproject_packages(text: str) -> set[str]:
    """Packages in [project].dependencies, optional/group dependency arrays, and
    Poetry's [tool.poetry.dependencies] keys. Other strings (name, description) are skipped."""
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
    return {norm_package(n) for n in names} - {"python"}


@dataclass
class Dependencies:
    files: dict[str, list[str]] = field(default_factory=dict)  # ecosystem -> files
    packages: dict[str, dict[str, tuple[str, Chunk]]] = field(default_factory=dict)
    # ecosystem -> package -> (file, chunk it is declared in)

    def all_files(self) -> list[str]:
        return [f for files in self.files.values() for f in files]


def dependencies(chunks: Sequence[Chunk]) -> Dependencies:
    """Every package declared in the job's dependency-file chunks."""
    deps = Dependencies()
    for chunk in chunks:
        file = dependency_file(chunk)
        if file is None:
            continue
        eco = DEPENDENCY_FILES[file]
        if file not in deps.files.setdefault(eco, []):
            deps.files[eco].append(file)
        for package in packages_in(file, chunk.text):
            deps.packages.setdefault(eco, {}).setdefault(package, (file, chunk))
    return deps


def line_with(chunk: Chunk, package: str) -> str:
    """The dependency line naming the package, copied exactly from the chunk."""
    for line in chunk.text.splitlines():
        if re.search(
            rf"(?<![\w-]){re.escape(package)}(?![\w-])", line.replace("_", "-"), re.IGNORECASE
        ):
            return line.strip().rstrip(",")
    return package


def _matches(package: str, patterns: set[str]) -> bool:
    return any(package.startswith(p[:-1]) if p.endswith("*") else package == p for p in patterns)


@dataclass
class Lookup:
    """Where (if anywhere) a tech claim's entity is declared."""

    outcome: Literal["found", "missing", "skipped"]
    entity: str | None
    detail: str
    package: str | None = None
    file: str | None = None
    chunk: Chunk | None = None
    searched: list[str] = field(default_factory=list)


def lookup(entity: str | None, claim_text: str, deps: Dependencies) -> Lookup:
    """Look a tech claim's entity up in the dependency files.

    - no dependency files at all, or none of an ecosystem that could list it: skipped
    - known entity (alias map): found / missing
    - unknown entity: tried as a package name itself; not there -> skipped (it may be
      a service like AWS that no dependency file lists)
    """
    name = normalize_entity(entity) or entity_in_text(claim_text)
    if not deps.files:
        return Lookup("skipped", name, "no dependency files in the sources")
    if name is None:
        return Lookup("skipped", None, "the claim names no technology")

    if name in ALIASES:
        ecos = [eco for eco in ALIASES[name] if eco in deps.files]
        if not ecos:
            return Lookup("skipped", name, f"no dependency file that could list {name}")
        for eco in ecos:
            for package, (file, chunk) in deps.packages.get(eco, {}).items():
                if _matches(package, ALIASES[name][eco]):
                    return Lookup("found", name, f"{package} is declared in {file}",
                                  package, file, chunk)  # fmt: skip
        searched = [f for eco in ecos for f in deps.files[eco]]
        label = min(p for eco in ecos for p in ALIASES[name][eco]).rstrip("*")
        return Lookup("missing", name, f"{name} is not in {', '.join(searched)}",
                      label, None, None, searched)  # fmt: skip

    package = norm_package(name)
    for packages in deps.packages.values():
        if package in packages:
            file, chunk = packages[package]
            return Lookup("found", name, f"{package} is declared in {file}", package, file, chunk)
    return Lookup("skipped", name, f"{name} is not a known package (may be a service)")
