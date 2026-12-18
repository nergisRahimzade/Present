"""Layer 1: claim extraction (VERIFIER_SPEC §6).

One LLM call for all sentences being verified splits them into atomic, typed
claims. Code then drops claims for unknown sentences, caps the script at
MAX_CLAIMS (numeric, then tech, then feature, then qualitative), and assigns
claim ids "v{version}-{sentence_id}-c{n}". A sentence may produce zero claims
(pure rhetoric); it is then not scored.
"""

from __future__ import annotations

from pydantic import BaseModel

from .config import MAX_CLAIMS
from .deps import normalize_entity
from .models import Claim, ClaimType, JsonLLM, Sentence

SYSTEM = """You split pitch sentences into atomic, checkable claims.
Rules:
1. One fact per claim. "Built with React and FastAPI" is two claims.
2. Make each claim self-contained: replace "it", "we", "our app" with the project name.
3. Copy numbers, units and names exactly as written. Never round or reword a number.
4. Skip pure rhetoric with no checkable fact (greetings, calls to action, "Imagine...").
   A sentence may produce zero claims.
5. type:
   - numeric: contains a number or metric (if a claim has any number, it is numeric)
   - tech: names a technology, library, framework, model, API or platform used to build the project
   - feature: says the product does something
   - qualitative: subjective description (fast, easy, secure)
6. entity: for tech claims, the technology name in lowercase (e.g. "react", "fastapi"); otherwise null.
7. sentence_id: copy the id in brackets before the sentence exactly (e.g. "S2", "c3").
Return JSON only: {"claims": [{"sentence_id": str, "text": str, "type": str, "entity": str|null}]}"""

TYPE_PRIORITY: list[ClaimType] = ["numeric", "tech", "feature", "qualitative"]


class _ProposedClaim(BaseModel):
    sentence_id: str
    text: str
    type: ClaimType
    entity: str | None = None


class _ExtractionOutput(BaseModel):
    claims: list[_ProposedClaim]


def prompt(sentences: list[Sentence], project_name: str | None = None) -> str:
    lines = "\n".join(f"[{s.sentence_id}] {s.text}" for s in sentences)
    name = f"Project name: {project_name}\n\n" if project_name else ""
    return f"{name}Split these sentences into atomic claims:\n\n{lines}"


def cap(proposed: list[_ProposedClaim], limit: int) -> list[_ProposedClaim]:
    """Keep at most `limit` claims by type priority; kept claims stay in script order."""
    if len(proposed) <= limit:
        return proposed
    ranked = sorted(range(len(proposed)), key=lambda i: TYPE_PRIORITY.index(proposed[i].type))
    keep = set(ranked[:limit])  # sorted() is stable: script order within a type
    return [p for i, p in enumerate(proposed) if i in keep]


async def extract_claims(
    sentences: list[Sentence],
    llm: JsonLLM,
    version: int = 1,
    project_name: str | None = None,
    max_claims: int = MAX_CLAIMS,
) -> list[Claim]:
    """Typed atomic claims, in script order. Raises the LLM's error."""
    if not sentences or max_claims <= 0:
        return []
    raw = await llm.complete_json(SYSTEM, prompt(sentences, project_name), _ExtractionOutput)
    output = _ExtractionOutput.model_validate(raw)

    order = {s.sentence_id: i for i, s in enumerate(sentences)}
    if len(sentences) == 1:  # one sentence: a mangled id ("chat" -> "s1") can only mean it
        only = sentences[0].sentence_id
        output.claims = [p.model_copy(update={"sentence_id": only}) for p in output.claims]
    proposed = [
        p.model_copy(update={"text": p.text.strip()})
        for p in output.claims
        if p.sentence_id in order and p.text.strip()
    ]
    proposed.sort(key=lambda p: order[p.sentence_id])  # stable: reply order within a sentence
    proposed = cap(proposed, max_claims)

    claims: list[Claim] = []
    count: dict[str, int] = {}
    for p in proposed:
        n = count[p.sentence_id] = count.get(p.sentence_id, 0) + 1
        claims.append(
            Claim(
                claim_id=f"v{version}-{p.sentence_id}-c{n}",
                sentence_id=p.sentence_id,
                text=p.text,
                type=p.type,
                entity=normalize_entity(p.entity) if p.type == "tech" else None,
            )
        )
    return claims
