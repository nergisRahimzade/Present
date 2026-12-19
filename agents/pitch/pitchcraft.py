"""Pitch voice and writer, shared by Coby's chat agent (agents/pitch/agent.py)
and the pipeline agent (agents/pitch_agent.py).

Two voices, both written for the ear and both held to the sources:

- formal   "keynote": complete sentences, no contractions, measured confidence.
- informal "demo day": contractions, "you" and "we", one relatable moment.

Creativity is allowed in framing (the hook, rhythm, one image) and never in
facts: every sentence must still be backed by the brief or the sources, because
the verifier checks each one.

Needs the repo root on sys.path (for `shared`).
"""

from __future__ import annotations

import json
import re

from shared import llm

TONES = ("formal", "informal")
ANGLES = ("technical", "impact", "market")
MAX_SENTENCES = {60: 8, 180: 20}
# Prompt budget. Paper briefs from the Scraper run 7-8k characters (title, abstract,
# method and results first, then features and tech), so the brief gets 12k.
BRIEF_CHARS = 12000
SOURCE_CHARS = 8000

VOICE = {
    "formal": {
        "label": "Formal (keynote)",
        "temperature": 0.4,
        "guide": (
            "Voice: a polished keynote. Complete sentences, no contractions, no slang, "
            "no exclamation marks. Confident and measured: precise verbs, plain nouns. "
            "Open with one crisp sentence that frames the problem. Then the solution, "
            "then proof from what was built, then a clear closing line. "
            "'We' is fine; avoid 'you guys', jokes and rhetorical questions."
        ),
    },
    "informal": {
        "label": "Informal (demo day)",
        "temperature": 0.8,
        "guide": (
            "Voice: talking to someone at a demo table. Use contractions and speak to "
            "'you' and 'we'. Open with a short, relatable moment drawn from the problem "
            "in the sources. Mix short punchy sentences with longer ones. At most one "
            "light touch of humour or wordplay, at most one exclamation mark, no emojis, "
            "no slang that will date."
        ),
    },
}

SHARED_RULES = (
    "Write for the ear: this will be spoken aloud. Vary sentence length. "
    "Use at most one metaphor. End on a line someone could quote. "
    "Each sentence makes one claim, and every claim must be supported by the brief "
    "or sources: never invent numbers, users, customers, awards or partners. "
    "Use American English spelling throughout (enrollment, color, organize, center). "
    "Avoid these words and phrases: {banned}."
)

# British -> American spellings the model slips into. Applied to every sentence after
# the LLM, so the spoken script and the verifier's input stay consistent.
_US = {
    "enrolment": "enrollment",
    "enrolments": "enrollments",
    "enrol": "enroll",
    "enrols": "enrolls",
    "fulfil": "fulfill",
    "fulfils": "fulfills",
    "instalment": "installment",
    "programme": "program",
    "programmes": "programs",
    "centre": "center",
    "centres": "centers",
    "licence": "license",
    "defence": "defense",
    "offence": "offense",
    "catalogue": "catalog",
    "analyse": "analyze",
    "analysed": "analyzed",
    "analysing": "analyzing",
    "travelling": "traveling",
    "travelled": "traveled",
    "modelling": "modeling",
    "labelled": "labeled",
    "labelling": "labeling",
    "cancelled": "canceled",
    "judgement": "judgment",
    "ageing": "aging",
    "grey": "gray",
    "towards": "toward",
    "whilst": "while",
    "amongst": "among",
    "learnt": "learned",
    "spelt": "spelled",
}
for _stem in (
    "colour",
    "favour",
    "behaviour",
    "honour",
    "labour",
    "neighbour",
    "rumour",
    "humour",
    "flavour",
    "harbour",
    "endeavour",
    "savour",
    "vapour",
):
    _us_stem = _stem[:-2] + "r"
    for _suf in ("", "s", "ed", "ing", "ful", "ite", "ites", "able", "hood"):
        _US[_stem + _suf] = _us_stem + _suf
for _stem in (
    "organis",
    "recognis",
    "realis",
    "optimis",
    "prioritis",
    "summaris",
    "customis",
    "personalis",
    "standardis",
    "minimis",
    "maximis",
    "utilis",
    "visualis",
    "authoris",
    "categoris",
    "emphasis",
    "apologis",
    "specialis",
    "finalis",
    "digitis",
    "monetis",
    "synchronis",
    "democratis",
    "localis",
):
    _us_stem = _stem[:-1] + "z"
    for _suf in ("e", "es", "ed", "ing", "ation", "ations", "er", "ers"):
        _US[_stem + _suf] = _us_stem + _suf
_US_RE = re.compile(r"\b(" + "|".join(sorted(_US, key=len, reverse=True)) + r")\b", re.IGNORECASE)


def americanize(text: str) -> str:
    """Fix British spellings, keeping the original capitalization."""

    def fix(m: re.Match) -> str:
        word = m.group(0)
        us = _US[word.lower()]
        if word.isupper():
            return us.upper()
        return us[0].upper() + us[1:] if word[0].isupper() else us

    return _US_RE.sub(fix, text)


AUDIENCE = {
    "judges": "Audience: hackathon judges. Lead with what was actually built and why it "
    "is clever; show the working parts.",
    "investors": "Audience: investors. Lead with the problem and who has it, then why this "
    "solution wins. Mention traction or market size only if the sources state it.",
    # Research talks (Present for Researchers). Same wording as agents/pitch_agent.py so
    # @coby-pitch and the default Pitch step write the same kind of talk.
    "conference": "Audience: researchers at a conference talk. They know the field; be "
    "precise and skip the basics. Structure: the problem the paper addresses, the method, "
    "the main result(s), then exactly one limitation. Use only numbers that appear "
    "verbatim in the BRIEF or SOURCES.",
    "committee": "Audience: a thesis or grant committee. They judge rigor: make the "
    "contribution and its evidence explicit. Structure: the problem the paper addresses, "
    "the method, the main result(s), then exactly one limitation. Use only numbers that "
    "appear verbatim in the BRIEF or SOURCES.",
}
RESEARCH = ("conference", "committee")

# Words that make a pitch sound generated. Kept short so the model can obey it.
BANNED = [
    "revolutionize",
    "revolutionary",
    "game-changer",
    "game changer",
    "seamless",
    "seamlessly",
    "leverage",
    "cutting-edge",
    "unlock",
    "empower",
    "synergy",
    "next-generation",
    "in today's fast-paced world",
    "look no further",
    "delve",
]

_INFORMAL_RE = re.compile(
    r"\b(informal|casual|relaxed|chill|friendly|conversational)\b", re.IGNORECASE
)
_FORMAL_RE = re.compile(r"\b(formal|professional|keynote|serious|corporate)\b", re.IGNORECASE)


_CUSTOM_RE = re.compile(
    r"\b(?:tone|voice|style|vibe)\s+(?:of|like)\s+(?P<a>[^.!?\n]{3,120})"
    r"|\b(?:speak|talk|sound|write|pitch it|pitch)\s+(?:like|as)\s+(?P<b>[^.!?\n]{3,120})",
    re.IGNORECASE,
)
CUSTOM = "custom:"


def custom(description: str) -> str:
    """A user-described voice, e.g. custom("a 20 year old researcher")."""
    return CUSTOM + " ".join(description.split())[:120]


def detect_custom(text: str) -> str | None:
    """'I want to speak with the tone of a 20 year old researcher' -> 'custom:a 20 year...'."""
    m = _CUSTOM_RE.search(text or "")
    if not m:
        return None
    desc = (m.group("a") or m.group("b")).strip().rstrip(",;:")
    desc = re.split(r"\s+(?:https?://|for\s+(?:investors|judges)\b)", desc)[0].strip()
    return custom(desc) if len(desc) >= 3 else None


def detect_tone(text: str) -> str | None:
    """A custom voice description wins, then 'informal' (which contains 'formal'),
    then 'formal'. None if the text asks for no voice."""
    found = detect_custom(text)
    if found:
        return found
    if _INFORMAL_RE.search(text or ""):
        return "informal"
    if _FORMAL_RE.search(text or ""):
        return "formal"
    return None


def resolve_tone(tone: str | None, audience: str = "judges") -> str:
    """An explicit tone wins; otherwise investors and research talks get formal, judges informal."""
    tone = (tone or "").strip()
    if tone.lower() in TONES:
        return tone.lower()
    if tone.lower().startswith(CUSTOM) and len(tone) > len(CUSTOM):
        return tone
    return "formal" if audience in ("investors", *RESEARCH) else "informal"


def voice(tone: str) -> dict:
    """label / temperature / guide for formal, informal or custom:<description>."""
    if tone in VOICE:
        return VOICE[tone]
    desc = tone.removeprefix(CUSTOM)
    return {
        "label": f"Custom ({desc})",
        "temperature": 0.7,
        "guide": (
            f"Voice: speak as {desc} would, naturally and in the first person plural. "
            "Pick up their word choice, rhythm and what they would care about, but do not "
            "caricature them or pile on slang; it must still sound like a real person "
            "giving a pitch."
        ),
    }


def style_prompt(tone: str, audience: str = "judges", angle: str | None = None) -> str:
    parts = [
        voice(tone)["guide"],
        AUDIENCE.get(audience, AUDIENCE["judges"]),
        SHARED_RULES.format(banned=", ".join(BANNED)),
    ]
    if angle:
        parts.append(f"Angle: {angle}.")
    return "\n".join(parts)


def banned_hits(sentences: list[str]) -> list[str]:
    text = " ".join(sentences).lower()
    return [w for w in BANNED if w in text]


async def _sentences(prompt: str, tone: str) -> list[str]:
    data = await llm.chat_json(
        [{"role": "user", "content": prompt}], temperature=voice(tone)["temperature"]
    )
    return [
        americanize(s.strip())
        for s in data.get("sentences", [])
        if isinstance(s, str) and s.strip()
    ]


async def _write(prompt: str, tone: str, n: int) -> list[str]:
    """One draft; if it used a banned phrase, one retry that names it."""
    sentences = (await _sentences(prompt, tone))[:n]
    hits = banned_hits(sentences)
    if hits and sentences:
        retry = (
            f"{prompt}\n\nYour previous draft used {', '.join(hits)}. "
            f"Rewrite it without those words, same facts:\n{json.dumps(sentences)}"
        )
        sentences = (await _sentences(retry, tone))[:n] or sentences
    return sentences


# --------------------------------------------------------------------------- #
# Pipeline: brief + chunks -> one claim per sentence
# --------------------------------------------------------------------------- #


def _vals(items: list[dict]) -> list[str]:
    return [i["value"] for i in items if i.get("value")]


def stub_script(brief: dict, tone: str | None = None) -> list[str]:
    """Rule-based draft for runs without an LLM key (keeps the pipeline testable)."""
    tone = resolve_tone(tone or brief.get("tone"), brief.get("audience", "judges"))
    name = (brief.get("name") or {}).get("value") or "Our project"
    out = []
    if brief.get("summary"):
        out.append(f"{name}: {brief['summary']['value']}")
    for feat in _vals(brief.get("features", []))[:4]:
        feat = feat.rstrip(".")
        out.append(f"{name} offers this: {feat}." if tone == "formal" else f"It does this: {feat}.")
    tech = _vals(brief.get("tech", []))[:4]
    if tech:
        out.append(
            f"It is built with {', '.join(tech)}."
            if tone == "formal"
            else f"Under the hood it's {', '.join(tech)}."
        )
    if brief.get("audience") not in RESEARCH:  # no sales line in a paper talk
        who = "investors" if brief.get("audience") == "investors" else "the judges"
        out.append(f"{name} is the most loved tool of its kind and we invite {who} to try it.")
    return out


async def llm_script(
    brief: dict, chunks: list[dict], n: int, angle: str, tone: str | None = None
) -> list[str]:
    audience = brief.get("audience", "judges")
    tone = resolve_tone(tone or brief.get("tone"), audience)
    context = "\n\n".join(f"[{c['chunk_id']}] {c['text']}" for c in chunks[:12])
    prompt = (
        f"Write a spoken pitch of at most {n} sentences.\n{style_prompt(tone, audience, angle)}\n"
        'Reply as JSON: {"sentences": ["...", "..."]}\n\n'
        f"BRIEF:\n{json.dumps(brief, ensure_ascii=False)[:BRIEF_CHARS]}"
        f"\n\nSOURCES:\n{context[:SOURCE_CHARS]}"
    )
    return await _write(prompt, tone, n)


def _first_sentence(text: str) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return (parts[0] if parts else text)[:240]


async def rewrite(sentence: str, claim: dict, evidence: str, tone: str = "informal") -> str:
    """Rewrite one sentence that failed fact-checking, keeping the pitch's voice."""
    if llm.available():
        prompt = (
            "This pitch sentence failed fact-checking. Rewrite it so it only says what the "
            "evidence supports, in the same voice as the rest of the pitch; if nothing fits, "
            "write a short true sentence from the evidence.\n"
            f"{voice(tone)['guide']}\n"
            'Reply as JSON: {"sentence": "..."}\n\n'
            f"SENTENCE: {sentence}\nVERDICT: {claim.get('verdict')} - {claim.get('reasoning')}\n"
            f"EVIDENCE: {evidence[:2000]}"
        )
        data = await llm.chat_json([{"role": "user", "content": prompt}], temperature=0.3)
        return americanize(str(data.get("sentence", "")).strip())
    return _first_sentence(evidence) if evidence else ""


# --------------------------------------------------------------------------- #
# Chat: a quick, unverified pitch from a description or fetched pages
# --------------------------------------------------------------------------- #


async def quick_pitch(
    material: str, tone: str, audience: str = "judges", length_sec: int = 60
) -> list[str]:
    n = MAX_SENTENCES.get(length_sec, 8)
    prompt = (
        f"Write a spoken {length_sec}-second pitch of at most {n} sentences about the project "
        f"described below.\n{style_prompt(tone, audience)}\n"
        'Reply as JSON: {"sentences": ["...", "..."]}\n\n'
        f"PROJECT MATERIAL:\n{material[:9000]}"
    )
    return await _write(prompt, tone, n)
