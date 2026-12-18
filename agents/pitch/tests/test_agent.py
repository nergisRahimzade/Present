"""Every card the agent can send must pass ASI:One's validation."""

import os
import sys
from pathlib import Path

os.environ.setdefault("AGENT_SEED_PHRASE", "unit test seed phrase, not a real agent")
os.environ["AGENTVERSE_API_KEY"] = ""  # never connect to Agentverse from tests
os.environ["PRESENT_IGNORE_AGENT_ENV"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fetch_hackkit.cards import collect_actions, validate

import agent


def _cards():
    return [
        agent.menu(),
        agent.mode_card("formal"),
        agent.remix_card("formal"),
        agent.remix_card("informal"),
    ]


def test_cards_are_valid() -> None:
    for card in _cards():
        assert validate(card.kind, card.payload) == []


def test_every_button_has_a_handler() -> None:
    for card in _cards():
        assert collect_actions(card.payload) <= set(agent.agent._action_handlers)
