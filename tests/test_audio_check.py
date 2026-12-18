"""Audio is only published when it actually plays.

Run: .venv/bin/python -m pytest tests/test_audio_check.py -q
"""

import asyncio
import http.server
import os
import socketserver
import sys
import threading
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENT_IGNORE_AGENT_ENV", "1")
os.environ.setdefault("AGENT_MODE", "local")

from agents.tts_agent import check_wav, link_ok  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def _wav(path, frames):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\0\0" * frames)
    return path


def test_zero_second_wav_is_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="only 0.0 s"):
        check_wav(_wav(tmp_path / "empty.wav", 0))


def test_broken_or_missing_wav_is_rejected(tmp_path):
    (tmp_path / "bad.wav").write_bytes(b"not audio")
    with pytest.raises(RuntimeError, match="unreadable"):
        check_wav(tmp_path / "bad.wav")
    with pytest.raises(RuntimeError, match="unreadable"):
        check_wav(tmp_path / "missing.wav")


def test_real_wav_passes():
    assert check_wav(FIXTURES / "tone.wav") == 1.0


def test_bought_links_are_checked(tmp_path):
    (tmp_path / "empty.mp3").write_bytes(b"")
    (tmp_path / "ok.mp3").write_bytes(b"ID3fake")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(tmp_path), **k)

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert asyncio.run(link_ok(f"{base}/ok.mp3"))
        assert not asyncio.run(link_ok(f"{base}/missing.mp3"))
        assert not asyncio.run(link_ok(f"{base}/empty.mp3"))
        assert not asyncio.run(link_ok("http://127.0.0.1:1/nothing.mp3"))
    finally:
        srv.shutdown()
