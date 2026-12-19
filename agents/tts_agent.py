"""TTS step (integration skeleton).

Verified -> final script -> audio file served by the job store at /audio/.

Voice: Runware TTS (inworld:tts@2, MP3; model in RUNWARE_MODEL) with RUNWARE_API_KEY and
RUNWARE_VOICE (default Olivia); on any error, audio_error says why and macOS
`say` is the fallback. If TTS_AGENT_ADDRESS is set, that bought TTS agent is
used instead of Runware. If audio fails entirely, the job still finishes and
the website reads the script with the browser's voice.

At the same time, Person A's run_extras (agents/extras.py) asks Santa's Slides
and Mock Judge. The job is marked done only after audio and extras have saved
their outputs or errors.

Run from the repo root:  python -m agents.tts_agent
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import shutil
import struct
import wave

import httpx
from uuid import uuid4

from uagents import Context

from shared import bought, jobstore
from shared.bought import BoughtChat
from shared.config import AUDIO_DIR, make_agent
from shared.messages import Verified

agent = make_agent("tts")
NAME = "tts"
chat = BoughtChat(agent)
URL = re.compile(r"https?://\S+")
log = logging.getLogger("tts")


async def say_to_file(text: str, path) -> None:
    if not shutil.which("say"):
        raise RuntimeError("macOS `say` not available on this machine")
    proc = await asyncio.create_subprocess_exec(
        "say", "-o", str(path), "--data-format=LEI16@22050", text,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    _, err = await asyncio.wait_for(proc.communicate(), timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"say failed: {err.decode()[:200]}")


MIN_AUDIO_SEC = 0.5


def check_wav(src) -> float:
    """Seconds of real audio in a WAV (a path, or a file object such as BytesIO for a
    downloaded one). Raises if the file is missing or broken, if the sample data is
    shorter than the header claims or under MIN_AUDIO_SEC, or if every sample is zero."""
    try:
        with wave.open(src if hasattr(src, "read") else str(src)) as w:
            rate, width, channels = w.getframerate(), w.getsampwidth(), w.getnchannels()
            claimed = w.getnframes()
            data = w.readframes(claimed)
    except (FileNotFoundError, wave.Error, EOFError, struct.error) as exc:
        raise RuntimeError(f"audio file is unreadable ({exc})") from exc
    frame_bytes = width * channels
    if not rate or not frame_bytes:
        raise RuntimeError("audio file is unreadable (no sample rate or width)")
    frames = len(data) // frame_bytes
    if frames < claimed:
        raise RuntimeError(f"audio file is truncated ({frames} of {claimed} frames)")
    secs = frames / rate
    if secs < MIN_AUDIO_SEC:
        raise RuntimeError(f"audio file is only {secs:.1f} s long")
    if data.count(128 if width == 1 else 0) == len(data):
        raise RuntimeError("audio file is silent (all samples at PCM midpoint)")
    return round(secs, 1)


# First bytes of the audio formats a TTS agent may send.
_AUDIO_MAGIC = (b"ID3", b"OggS", b"fLaC", b"\x1aE\xdf\xa3")


def looks_like_audio(head: bytes, content_type: str) -> bool:
    """Decide from the first bytes, not the Content-Type alone (servers mislabel)."""
    ctype = content_type.split(";")[0].strip().lower()
    if ctype.startswith(("text/", "application/json", "application/xml")):
        return False
    if head.startswith(b"RIFF"):
        return _is_wav(head)
    if head.startswith(_AUDIO_MAGIC) or head[4:8] == b"ftyp":  # wav/mp3/ogg/flac/webm/m4a
        return True
    return len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0  # MPEG frame sync


# A remote WAV is downloaded and checked in full; one bigger than this can't be, so it
# is refused (3 min of 16-bit 44.1 kHz stereo is about 32 MB).
MAX_REMOTE_WAV_BYTES = 40 * 1024 * 1024


def _is_wav(head: bytes) -> bool:
    return head[:4] == b"RIFF" and head[8:12] == b"WAVE"


async def link_ok(url: str) -> bool:
    """A bought agent's audio link must answer 2xx with bytes that are really audio.
    A WAV gets the same payload check as our own file (check_wav: not truncated,
    not header-only, long enough, not silent)."""
    try:
        async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                if resp.status_code >= 400:
                    return False
                body = b""
                async for chunk in resp.aiter_bytes():
                    body += chunk
                    if len(body) >= 16 and not _is_wav(body):
                        break  # other formats: the first bytes decide
                    if len(body) > MAX_REMOTE_WAV_BYTES:
                        return False
                if not looks_like_audio(body[:16], resp.headers.get("content-type", "")):
                    return False
                if _is_wav(body):
                    check_wav(io.BytesIO(body))  # raises if it wouldn't play
                return True
    except (httpx.HTTPError, RuntimeError):
        return False


async def fallback_audio(job_id: str, text: str) -> dict:
    """Make audio with the local voice. Returns the outputs to store: audio_url,
    audio_source and audio_duration_sec, or only audio_error (the website then
    reads the script with the browser's voice)."""
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    path = AUDIO_DIR / f"{job_id}.wav"
    try:
        await say_to_file(text, path)
        secs = check_wav(path)  # publish only audio that actually plays
    except Exception as exc:
        path.unlink(missing_ok=True)
        return {"audio_error": str(exc)}
    return {"audio_url": f"/audio/{path.name}", "audio_source": "say",
            "audio_duration_sec": secs}


# --------------------------------------------------------------------------- #
# Runware TTS (main voice), macOS `say` as the fallback
# --------------------------------------------------------------------------- #

RUNWARE_URL = "https://api.runware.ai/v1"
RUNWARE_MODEL = os.getenv("RUNWARE_MODEL", "inworld:tts@2")
RUNWARE_MIN, RUNWARE_MAX = 2, 2000  # characters per request
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_logged_raw = False


def split_for_tts(text: str, limit: int = 1900) -> list[str]:
    """Join sentences into parts of at most `limit` characters, cutting only at
    sentence ends. A single sentence longer than `limit` is cut at word breaks."""
    parts: list[str] = []
    cur = ""
    for sent in (x.strip() for x in _SENTENCE_END.split(text or "")):
        if not sent:
            continue
        while len(sent) > limit:  # very long sentence: cut at the last space
            cut = sent.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if cur:
                parts.append(cur)
                cur = ""
            parts.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if cur and len(cur) + 1 + len(sent) > limit:
            parts.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}" if cur else sent
    if cur:
        parts.append(cur)
    return [p for p in parts if len(p) >= RUNWARE_MIN]


async def runware_tts(text: str) -> bytes:
    """One Runware audioInference task per part, all sent at once; the MP3s are
    downloaded and joined in the original order (MP3 frames play back to back)."""
    global _logged_raw
    key = os.getenv("RUNWARE_API_KEY", "").strip()
    if not key:
        raise RuntimeError("RUNWARE_API_KEY is not set")
    voice = os.getenv("RUNWARE_VOICE", "").strip() or "Olivia"
    parts = split_for_tts(text)
    if not parts:
        raise RuntimeError("no text to speak")
    headers = {"Authorization": f"Bearer {key}"}
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        async def one(part: str) -> bytes:
            global _logged_raw
            task = {"taskType": "audioInference", "taskUUID": str(uuid4()),
                    "model": RUNWARE_MODEL, "outputType": "URL", "outputFormat": "MP3",
                    "speech": {"text": part, "voice": voice}}
            r = await client.post(RUNWARE_URL, json=[task], headers=headers)
            body = r.json() if r.headers.get("content-type", "").startswith(
                "application/json") else {"raw": r.text[:500]}
            if not _logged_raw:
                _logged_raw = True
                log.info(f"Runware first raw response: {json.dumps(body)[:2000]}")
            if r.status_code >= 400 or body.get("errors"):
                raise RuntimeError(f"Runware HTTP {r.status_code}: "
                                   f"{json.dumps(body.get('errors') or body)[:300]}")
            url = body["data"][0]["audioURL"]
            audio = await client.get(url)
            audio.raise_for_status()
            if not looks_like_audio(audio.content[:16], audio.headers.get("content-type", "")):
                raise RuntimeError("Runware audio URL did not return audio")
            return audio.content

        chunks = await asyncio.gather(*(one(p) for p in parts))
    return b"".join(chunks)


async def bought_audio(ctx: Context, job_id: str, text: str) -> dict | None:
    """A bought TTS agent at TTS_AGENT_ADDRESS, if one is configured (it then takes
    Runware's place). Returns outputs, or None to fall back to `say`."""
    reply = await chat.ask(ctx, "TTS", text, timeout=60)
    links = (reply.uris + URL.findall(reply.text)) if reply else []
    for link in links:
        if await link_ok(link):
            await jobstore.event(job_id, NAME, "Audio from the bought TTS agent")
            return {"audio_url": link, "audio_source": "bought"}
    if reply is not None:
        why = "a link that doesn't play" if links else "no audio link"
        await jobstore.event(job_id, NAME, f"Bought TTS agent sent {why}; using `say`",
                             level="warning")
    return None


async def make_audio(ctx: Context, job_id: str, text: str) -> dict:
    """Outputs for the job: Runware first (or the bought TTS agent, when
    TTS_AGENT_ADDRESS is set), then `say`. If Runware fails, audio_error says why;
    the fallback's audio_url still plays if `say` works."""
    out: dict = {}
    if bought.address("TTS"):
        got = await bought_audio(ctx, job_id, text)
        if got:
            return got
        fb = await fallback_audio(job_id, text)
        await jobstore.event(job_id, NAME, f"No audio: {fb['audio_error']}" if
                             "audio_error" in fb else "Audio ready (fallback voice)",
                             level="warning" if "audio_error" in fb else "info")
        return fb
    try:
        mp3 = await runware_tts(text)
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        path = AUDIO_DIR / f"{job_id}.mp3"
        path.write_bytes(mp3)
        await jobstore.event(job_id, NAME, f"Audio from Runware ({len(mp3) // 1024} KB)")
        return {"audio_url": f"/audio/{path.name}", "audio_source": "runware"}
    except Exception as exc:
        out["audio_error"] = f"Runware TTS failed: {type(exc).__name__}: {exc}"
        await jobstore.event(job_id, NAME, f"{out['audio_error']}; using `say`",
                             level="warning")
    fb = await fallback_audio(job_id, text)
    if "audio_error" in fb:
        out["audio_error"] = f"{out['audio_error']}; fallback: {fb['audio_error']}"
        await jobstore.event(job_id, NAME, f"No audio: {fb['audio_error']}", level="warning")
    else:
        out.update(fb)
        await jobstore.event(job_id, NAME, "Audio ready (fallback voice)")
    return out


# Person A's bought-agent calls (Santa's Slides, Mock Judge). Until agents/extras.py
# lands, a stub saves both errors so the website still shows every panel.
try:
    from agents.extras import run_extras  # type: ignore
except ImportError:  # pragma: no cover - replaced when Person A pushes extras.py
    async def run_extras(ctx, chat, job_id):
        for kind in ("slides_error", "judge_error"):
            await jobstore.put(job_id, "outputs",
                               {"kind": kind, "value": "not available yet (extras not installed)"})


async def _extras(ctx, job_id: str) -> None:
    try:
        await run_extras(ctx, chat, job_id)
    except Exception as exc:  # extras never sink the job; their panels show the error
        msg = f"{type(exc).__name__}: {exc}"
        for kind in ("slides_error", "judge_error"):
            await jobstore.put(job_id, "outputs", {"kind": kind, "value": msg})
        await jobstore.event(job_id, NAME, f"Slides / Q&A failed: {msg}", level="warning")


@agent.on_message(model=Verified)
async def on_verified(ctx: Context, sender: str, msg: Verified):
    """Audio and the bought extras run at the same time. The job is marked done only
    after both have saved their outputs (or errors)."""
    job_id = msg.job_id
    try:
        await jobstore.status(job_id, "tts")
        scripts = await jobstore.get(job_id, "scripts")
        text = " ".join(s["text"] for s in scripts[-1]["sentences"])

        async def audio():
            out = await make_audio(ctx, job_id, text)
            for kind, value in out.items():
                await jobstore.put(job_id, "outputs", {"kind": kind, "value": value})

        await asyncio.gather(audio(), _extras(ctx, job_id))
        await jobstore.status(job_id, "done")
    except Exception as exc:
        ctx.logger.exception("tts failed")
        await jobstore.fail(job_id, NAME, exc)


if __name__ == "__main__":
    agent.run()
