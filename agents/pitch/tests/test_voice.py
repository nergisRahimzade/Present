"""Voice selection and the writer's guardrails (no network, no LLM)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import pitchcraft as pc


def test_detect_tone() -> None:
    assert pc.detect_tone("make it informal please") == "informal"
    assert pc.detect_tone("keep it casual") == "informal"
    assert pc.detect_tone("Formal, for the board") == "formal"
    assert pc.detect_tone("pitch https://github.com/a/b") is None


def test_resolve_tone_defaults_by_audience() -> None:
    assert pc.resolve_tone(None, "investors") == "formal"
    assert pc.resolve_tone("", "judges") == "informal"
    assert pc.resolve_tone("formal", "judges") == "formal"


def test_style_prompt_carries_voice_and_rules() -> None:
    p = pc.style_prompt("formal", "investors", "market")
    assert "no contractions" in p and "investors" in p and "market" in p
    assert "seamless" in p  # banned list is spelled out


def test_banned_hits() -> None:
    assert pc.banned_hits(["We built a seamless flow."]) == ["seamless"]
    assert pc.banned_hits(["We built a fast flow."]) == []


def test_stub_script_changes_with_tone() -> None:
    brief = {
        "name": {"value": "Present"},
        "features": [{"value": "checks every claim"}],
        "tech": [{"value": "Python"}],
    }
    assert "It is built with Python." in pc.stub_script(brief, "formal")
    assert "Under the hood it's Python." in pc.stub_script(brief, "informal")


def test_custom_voice_from_free_text() -> None:
    t = pc.detect_tone("I want to speak with the tone of a 20 year old researcher")
    assert t == "custom:a 20 year old researcher"
    assert pc.detect_tone("make it sound like a sports commentator for investors") == (
        "custom:a sports commentator"
    )
    assert pc.resolve_tone(t, "investors") == t
    v = pc.voice(t)
    assert "20 year old researcher" in v["guide"] and v["label"].startswith("Custom")
    assert "20 year old researcher" in pc.style_prompt(t)


def test_americanize_spelling() -> None:
    s = "An enrolment contract there. Colours and Organised teams analyse the programme."
    assert pc.americanize(s) == (
        "An enrollment contract there. Colors and Organized teams analyze the program."
    )
    assert pc.americanize("Emphasis stays.") == "Emphasis stays."
    assert "American English" in pc.style_prompt("informal")


async def test_long_paper_brief_reaches_the_prompt(monkeypatch) -> None:
    seen = {}

    async def fake_chat_json(messages, **kw):
        seen["prompt"] = messages[0]["content"]
        return {"sentences": ["One."]}

    monkeypatch.setattr(pc.llm, "chat_json", fake_chat_json)
    brief = {"title": "x" * 7500, "tech": [{"value": "TECH_AT_THE_END"}]}
    await pc.llm_script(brief, [], 8, "technical", "formal")
    assert "TECH_AT_THE_END" in seen["prompt"]
