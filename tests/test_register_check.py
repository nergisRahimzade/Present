"""scripts/register_agents.py must check every seed the pipeline needs before registering.

Run: .venv/bin/python -m pytest tests/test_register_check.py -q
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

GOOD = {"SCRAPER_SEED": "test-seed-scraper-aaaaaaaa", "PITCH_SEED": "test-seed-pitch-bbbbbbbb",
        "VERIFIER_SEED": "test-seed-verifier-cccccc", "TTS_SEED": "test-seed-tts-dddddddddd"}


def _check(**env):
    full = {**os.environ, "PRESENT_IGNORE_AGENT_ENV": "1", "AGENTVERSE_API_KEY": "test-key",
            **GOOD, **env}
    out = subprocess.run([sys.executable, "-W", "ignore", "scripts/register_agents.py", "--check"],
                         cwd=ROOT, env=full, capture_output=True, text=True, timeout=60)
    return out.returncode, out.stdout + out.stderr


def test_all_seeds_ok():
    code, out = _check()
    assert code == 0, out
    assert out.count("agent1q") == 3


def test_missing_tts_seed_is_reported():
    code, out = _check(TTS_SEED="")
    assert code == 1 and "TTS_SEED" in out, out


def test_tts_seed_equal_to_a_submitted_agent_is_refused():
    code, out = _check(TTS_SEED=GOOD["PITCH_SEED"])
    assert code == 1 and "same seed" in out, out


def test_missing_api_key_is_reported():
    code, out = _check(AGENTVERSE_API_KEY="")
    assert code == 1 and "AGENTVERSE_API_KEY" in out, out
