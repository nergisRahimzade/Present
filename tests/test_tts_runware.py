"""Runware TTS (main voice), `say` fallback, and audio + extras before 'done'.

No network: Runware and its audio URLs are a local fake server.
Run: .venv/bin/python -m pytest tests/test_tts_runware.py -q
"""

import asyncio
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PRESENT_IGNORE_AGENT_ENV", "1")
os.environ.setdefault("AGENT_MODE", "local")

import agents.tts_agent as tts  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x64" + b"\x00" * 200


# ---- split_for_tts ----------------------------------------------------------------------

def test_split_keeps_sentences_whole_and_under_the_limit():
    sents = [f"Sentence number {i} says something about the paper." for i in range(80)]
    text = " ".join(sents)
    parts = tts.split_for_tts(text, limit=300)
    assert all(2 <= len(p) <= 300 for p in parts)
    assert " ".join(parts) == text  # nothing lost, order kept, cuts only between sentences
    assert all(p.endswith(".") for p in parts)


def test_split_one_minute_and_three_minute_scripts():
    one_min = " ".join(["Our method aligns claims with their sources."] * 18)   # ~800 chars
    three_min = " ".join(["We test it on three benchmarks and report each result."] * 46)
    assert len(tts.split_for_tts(one_min)) == 1
    parts = tts.split_for_tts(three_min)
    assert len(three_min) > 2000 and len(parts) == 2
    assert all(len(p) <= 1900 for p in parts)


def test_split_cuts_an_overlong_sentence_at_spaces():
    parts = tts.split_for_tts("word " * 1000, limit=1900)
    assert all(len(p) <= 1900 for p in parts) and len(parts) == 3


# ---- runware_tts against a fake Runware ----------------------------------------------------

class FakeRunware:
    def __init__(self, mode="ok", delay_first=0.0):
        self.mode, self.delay_first, self.requests = mode, delay_first, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.headers.get("Authorization"), body))
                task = body[0]
                idx = len(outer.requests)
                if outer.mode == "error":
                    return self._json(400, {"errors": [{"code": "invalidApiKey"}]})
                if idx == 1 and outer.delay_first:
                    time.sleep(outer.delay_first)  # first part answers last
                self._json(200, {"data": [{"taskType": "audioInference",
                                           "taskUUID": task["taskUUID"],
                                           "audioURL": f"{outer.base}/a/{task['taskUUID']}.mp3"}]})

            def do_GET(self):
                uuid = self.path.rsplit("/", 1)[-1].removesuffix(".mp3")
                text = next(b[0]["speech"]["text"] for _, b in outer.requests
                            if b[0]["taskUUID"] == uuid)
                payload = (b"<html>nope</html>" if outer.mode == "html"
                           else MP3 + f"|{text[:12]}|".encode())
                self.send_response(200)
                self.send_header("Content-Type", "text/html" if outer.mode == "html"
                                 else "audio/mpeg")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def _json(self, code, obj):
                data = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()


@pytest.fixture()
def runware(monkeypatch):
    servers = []

    def make(**kw):
        fake = FakeRunware(**kw)
        servers.append(fake)
        monkeypatch.setattr(tts, "RUNWARE_URL", fake.base + "/v1")
        monkeypatch.setenv("RUNWARE_API_KEY", "test-key")
        monkeypatch.delenv("RUNWARE_VOICE", raising=False)
        return fake

    yield make
    for s in servers:
        s.close()


def test_runware_request_shape_and_order(runware):
    fake = runware(delay_first=0.3)
    text = " ".join(f"Part {i} of the talk has its own sentence here." for i in range(60))
    parts = tts.split_for_tts(text)
    audio = asyncio.run(tts.runware_tts(text))
    assert len(fake.requests) == len(parts) >= 2
    auth, body = fake.requests[0]
    assert auth == "Bearer test-key"
    task = body[0]
    assert task["taskType"] == "audioInference" and task["model"] == "inworld:tts@1.5-mini"
    assert task["outputType"] == "URL" and task["outputFormat"] == "MP3"
    assert task["speech"]["voice"] == "Olivia"
    # joined in the original order even though the first request finished last
    markers = [p[:12] for p in parts]
    pos = [audio.index(f"|{m}|".encode()) for m in markers]
    assert pos == sorted(pos)


def test_runware_errors_raise(runware):
    runware(mode="error")
    with pytest.raises(RuntimeError, match="Runware HTTP 400"):
        asyncio.run(tts.runware_tts("Hello there, committee."))


def test_runware_html_instead_of_audio_raises(runware):
    runware(mode="html")
    with pytest.raises(RuntimeError, match="did not return audio"):
        asyncio.run(tts.runware_tts("Hello there, committee."))


def test_missing_key_raises(monkeypatch):
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RUNWARE_API_KEY"):
        asyncio.run(tts.runware_tts("Hello there."))


# ---- on_verified: audio + extras, then done -------------------------------------------------

class Store:
    def __init__(self):
        self.outputs, self.events, self.statuses = {}, [], []

    def install(self, monkeypatch, text="We study claim checking. It works."):
        async def put(job_id, part, body):
            assert self.statuses[-1] != "done", "nothing may be written after done"
            self.outputs[body["kind"]] = body["value"]

        async def get(job_id, part):
            return [{"sentences": [{"text": text}]}]

        async def status(job_id, s, *a, **k):
            self.statuses.append(s)

        async def event(job_id, agent, msg, level="info"):
            self.events.append((level, msg))

        async def fail(job_id, agent, exc):
            self.statuses.append("failed")

        for name, fn in (("put", put), ("get", get), ("status", status), ("event", event),
                         ("fail", fail)):
            monkeypatch.setattr(tts.jobstore, name, fn)
        monkeypatch.delenv("TTS_AGENT_ADDRESS", raising=False)
        return self


def _run():
    asyncio.run(tts.on_verified(None, "verifier", tts.Verified(job_id="j1", score=0.9)))


def _extras_ok(delay=0.0):
    async def run_extras(ctx, chat, job_id):
        await asyncio.sleep(delay)
        await tts.jobstore.put(job_id, "outputs", {"kind": "slides_url", "value": "https://x/d.pptx"})
        await tts.jobstore.put(job_id, "outputs",
                               {"kind": "judge_questions", "value": json.dumps(["q"] * 5)})
    return run_extras


def test_runware_audio_and_extras_saved_before_done(runware, monkeypatch, tmp_path):
    runware()
    store = Store().install(monkeypatch)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "run_extras", _extras_ok(delay=0.2))
    _run()
    assert store.statuses[-1] == "done"
    assert store.outputs["audio_url"] == "/audio/j1.mp3"
    assert store.outputs["audio_source"] == "runware"
    assert (tmp_path / "j1.mp3").read_bytes().startswith(b"ID3")
    assert "slides_url" in store.outputs and "judge_questions" in store.outputs


def test_audio_and_extras_run_at_the_same_time(runware, monkeypatch, tmp_path):
    runware(delay_first=0.5)
    Store().install(monkeypatch)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "run_extras", _extras_ok(delay=0.5))
    t = time.monotonic()
    _run()
    assert time.monotonic() - t < 0.9  # 0.5 + 0.5 if they ran one after the other


def test_runware_down_falls_back_to_say(runware, monkeypatch, tmp_path):
    runware(mode="error")
    store = Store().install(monkeypatch)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)
    monkeypatch.setattr(tts, "run_extras", _extras_ok())

    async def fake_say(text, path):
        Path(path).write_bytes((FIXTURES / "tone.wav").read_bytes())

    monkeypatch.setattr(tts, "say_to_file", fake_say)
    _run()
    assert store.statuses[-1] == "done"
    assert store.outputs["audio_source"] == "say"
    assert store.outputs["audio_url"] == "/audio/j1.wav"
    assert "Runware" in store.outputs["audio_error"]


def test_everything_down_still_finishes(monkeypatch, tmp_path):
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    store = Store().install(monkeypatch)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)

    async def say_fails(text, path):
        raise RuntimeError("no voice")

    async def extras_crash(ctx, chat, job_id):
        raise ConnectionError("bought agents unreachable")

    monkeypatch.setattr(tts, "say_to_file", say_fails)
    monkeypatch.setattr(tts, "run_extras", extras_crash)
    _run()
    assert store.statuses[-1] == "done"
    assert "audio_url" not in store.outputs and store.outputs["audio_error"]
    assert "unreachable" in store.outputs["slides_error"]
    assert "unreachable" in store.outputs["judge_error"]


def test_stub_extras_until_person_a_lands(monkeypatch, tmp_path):
    """Without agents/extras.py the stub still writes both panel errors."""
    import importlib.util
    if importlib.util.find_spec("agents.extras"):
        pytest.skip("Person A's extras.py is installed")
    store = Store().install(monkeypatch)
    monkeypatch.delenv("RUNWARE_API_KEY", raising=False)
    monkeypatch.setattr(tts, "AUDIO_DIR", tmp_path)

    async def say_fails(text, path):
        raise RuntimeError("no voice")

    monkeypatch.setattr(tts, "say_to_file", say_fails)
    _run()
    assert store.statuses[-1] == "done"
    assert store.outputs["slides_error"] and store.outputs["judge_error"]
