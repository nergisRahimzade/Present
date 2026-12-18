"""VERIFIER_SPEC §12.2: the StudyBuddy end-to-end fixture.

Chunks A-E, script v1 and v2, and a fake LLM that answers like a model would:
it calls the 95% claim "supported" quoting chunk C (87%), so the test proves
code overrides the judge.
"""

from __future__ import annotations

from fake_llm import claim_ids_in, claim_text_in

REPO = "https://github.com/studybuddy/studybuddy"
README = f"{REPO}#readme"
A = "StudyBuddy turns your class notes into practice quizzes."
B = "Frontend: React + Vite."
C = "Our quiz generator reached 87% accuracy in testing."

CHUNKS = [
    {"chunk_id": "A", "url": README, "text": A},
    {"chunk_id": "B", "url": README, "text": B},
    {"chunk_id": "C", "url": README, "text": C},
    {"chunk_id": "D", "url": f"{REPO}/blob/main/requirements.txt", "text": "flask\nopenai"},
    {
        "chunk_id": "E",
        "url": f"{REPO}/blob/main/package.json",
        "text": '"react": "^18.2.0", "vite": "^5.0.0"',
    },
]

V1 = [("S1", A), ("S2", "Built with React and FastAPI, it reaches 95% accuracy.")]
V2 = [("S1", A), ("S2", "Built with React and Flask, it reached 87% accuracy in testing.")]

QUIZZES = "StudyBuddy turns your class notes into practice quizzes"
REACT = "StudyBuddy is built with React"
FASTAPI = "StudyBuddy is built with FastAPI"
ACC_95 = "StudyBuddy reaches 95% accuracy"
FLASK = "StudyBuddy is built with Flask"
ACC_87 = "StudyBuddy reached 87% accuracy in testing"

_CLAIMS = {
    "S1": [(QUIZZES, "feature", None)],
    "S2v1": [(REACT, "tech", "react"), (FASTAPI, "tech", "fastapi"), (ACC_95, "numeric", None)],
    "S2v2": [(REACT, "tech", "react"), (FLASK, "tech", "flask"), (ACC_87, "numeric", None)],
}


def extract(prompt: str) -> dict:
    claims = []
    if "[S1]" in prompt:
        claims += [("S1", *c) for c in _CLAIMS["S1"]]
    if "[S2]" in prompt:
        key = "S2v2" if "Flask" in prompt else "S2v1"
        claims += [("S2", *c) for c in _CLAIMS[key]]
    return {
        "claims": [
            {"sentence_id": sid, "text": text, "type": kind, "entity": entity}
            for sid, text, kind, entity in claims
        ]
    }


# What the fake judge answers, by claim text.
VERDICTS = {
    QUIZZES: {"verdict": "supported", "quote": A, "chunk_id": "A"},
    REACT: {"verdict": "supported", "quote": B, "chunk_id": "B"},
    FASTAPI: {"verdict": "not_enough_info", "quote": "", "chunk_id": None},
    ACC_95: {"verdict": "supported", "quote": C, "chunk_id": "C"},  # wrong on purpose
    FLASK: {"verdict": "not_enough_info", "quote": "", "chunk_id": None},
    ACC_87: {"verdict": "supported", "quote": C, "chunk_id": "C"},
}


def judge(prompt: str) -> dict:
    return {
        "results": [
            {"claim_id": cid, "reasoning": "fake judge", **VERDICTS[claim_text_in(prompt, cid)]}
            for cid in claim_ids_in(prompt)
        ]
    }
