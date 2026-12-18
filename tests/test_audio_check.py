"""Audio is only published when it actually plays.

Run: .venv/bin/python -m pytest tests/test_audio_check.py -q
"""

import asyncio
import http.server
import os
import socketserver
import struct
import sys
import threading
import wave
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENT_IGNORE_AGENT_ENV", "1")
os.environ.setdefault("AGENT_MODE", "local")

import agents.tts_agent as tts  # noqa: E402
from agents.tts_agent import check_wav, link_ok  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def _wav(path, frames, value=0):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(struct.pack("<h", value) * frames)
    return path


# ---- the WAV the fallback voice writes -------------------------------------------------

def test_zero_second_wav_is_rejected(tmp_path):
    with pytest.raises(RuntimeError):
        check_wav(_wav(tmp_path / "empty.wav", 0))


def test_header_claims_audio_but_payload_is_missing(tmp_path):
    good = (FIXTURES / "tone.wav").read_bytes()
    (tmp_path / "no-data.wav").write_bytes(good[:44])  # header says 1 s, no samples follow
    with pytest.raises(RuntimeError):
        check_wav(tmp_path / "no-data.wav")


def test_truncated_wav_is_rejected(tmp_path):
    good = (FIXTURES / "tone.wav").read_bytes()
    (tmp_path / "cut.wav").write_bytes(good[:44 + 2000])  # 0.125 s of the 1 s it claims
    with pytest.raises(RuntimeError):
        check_wav(tmp_path / "cut.wav")


def test_all_zero_samples_are_rejected(tmp_path):
    with pytest.raises(RuntimeError, match="silent"):
        check_wav(_wav(tmp_path / "silent.wav", 8000, value=0))


def test_broken_or_missing_wav_is_rejected(tmp_path):
    (tmp_path / "bad.wav").write_bytes(b"not audio")
    with pytest.raises(RuntimeError, match="unreadable"):
        check_wav(tmp_path / "bad.wav")
    with pytest.raises(RuntimeError, match="unreadable"):
        check_wav(tmp_path / "missing.wav")


def test_real_wav_passes():
    assert check_wav(FIXTURES / "tone.wav") == 1.0


# ---- links a bought TTS agent sends ----------------------------------------------------

def _serve(tmp_path, types):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(tmp_path), **k)

        def guess_type(self, path):
            return types.get(Path(path).name, "application/octet-stream")

        def log_message(self, *a):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_bought_links_are_checked(tmp_path):
    (tmp_path / "tone.wav").write_bytes((FIXTURES / "tone.wav").read_bytes())
    (tmp_path / "id3.mp3").write_bytes(b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\0" * 64)
    (tmp_path / "frames.mp3").write_bytes(b"\xff\xfb\x90\x64" + b"\0" * 64)
    (tmp_path / "empty.mp3").write_bytes(b"")
    (tmp_path / "login.mp3").write_bytes(b"<!doctype html><html><body>Sign in</body></html>")
    (tmp_path / "note.mp3").write_bytes(b"Your audio is being prepared, check back later.")
    srv, base = _serve(tmp_path, {"tone.wav": "audio/wav", "id3.mp3": "audio/mpeg",
                                  "frames.mp3": "application/octet-stream",
                                  "empty.mp3": "audio/mpeg", "login.mp3": "text/html",
                                  "note.mp3": "audio/mpeg"})
    try:
        ok = lambda name: asyncio.run(link_ok(f"{base}/{name}"))  # noqa: E731
        assert ok("tone.wav") and ok("id3.mp3") and ok("frames.mp3")
        assert not ok("login.mp3"), "HTTP 200 HTML page must not count as audio"
        assert not ok("note.mp3"), "text served as audio/mpeg must not count"
        assert not ok("empty.mp3")
        assert not ok("missing.mp3")
        assert not asyncio.run(link_ok("http://127.0.0.1:1/nothing.mp3"))
    finally:
        srv.shutdown()


# ---- what the job ends up with -----------------------------------------------------------

def test_say_success_publishes_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)

    async def fake_say(text, path):
        Path(path).write_bytes((FIXTURES / "tone.wav").read_bytes())

    monkeypatch.setattr(tts, "say_to_file", fake_say)
    out = asyncio.run(tts.fallback_audio("job1", "hello"))
    assert out == {"audio_url": "/audio/job1.wav", "audio_source": "say",
                   "audio_duration_sec": 1.0}


def test_say_empty_output_leads_to_browser_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)

    async def empty_say(text, path):
        _wav(path, 0)

    monkeypatch.setattr(tts, "say_to_file", empty_say)
    out = asyncio.run(tts.fallback_audio("job2", "hello"))
    assert "audio_url" not in out and out["audio_error"]  # the website uses its browser voice
    assert not (tmp_path / "job2.wav").exists()
