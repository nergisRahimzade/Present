"""TTS step (integration skeleton).

Verified -> final script -> audio file served by the job store at /audio/.

First asks the bought Agentverse TTS agent at TTS_AGENT_ADDRESS (chat
protocol; any audio link it replies with is used). If that is unset, times out
or returns no link, falls back to macOS's built-in `say`. If audio fails
entirely, the job still finishes with the verified script and a warning.

Run from the repo root:  python -m agents.tts_agent
"""

from __future__ import annotations

import asyncio
import io
import re
import shutil
import struct
import wave

import httpx
from uagents import Context

from shared import jobstore
from shared.bought import BoughtChat
from shared.config import AUDIO_DIR, make_agent
from shared.messages import Verified

agent = make_agent("tts")
NAME = "tts"
chat = BoughtChat(agent)
URL = re.compile(r"https?://\S+")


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


@agent.on_message(model=Verified)
async def on_verified(ctx: Context, sender: str, msg: Verified):
    job_id = msg.job_id
    try:
        await jobstore.status(job_id, "tts")
        scripts = await jobstore.get(job_id, "scripts")
        text = " ".join(s["text"] for s in scripts[-1]["sentences"])
        reply = await chat.ask(ctx, "TTS", text, timeout=90)
        links = (reply.uris + URL.findall(reply.text)) if reply else []
        good = None
        for link in links:
            if await link_ok(link):
                good = link
                break
        if good:
            await jobstore.put(job_id, "outputs", {"kind": "audio_url", "value": good})
            await jobstore.put(job_id, "outputs", {"kind": "audio_source", "value": "bought"})
            await jobstore.event(job_id, NAME, "Audio from the bought TTS agent")
        else:
            if reply is not None:
                why = "a link that doesn't play" if links else "no audio link"
                await jobstore.event(job_id, NAME, f"Bought TTS agent sent {why}; using `say`",
                                     level="warning")
            out = await fallback_audio(job_id, text)
            for kind, value in out.items():
                await jobstore.put(job_id, "outputs", {"kind": kind, "value": value})
            if "audio_error" in out:
                await jobstore.event(job_id, NAME, f"No audio: {out['audio_error']}",
                                     level="warning")
            else:
                await jobstore.event(job_id, NAME, "Audio ready (fallback voice)")
        await jobstore.status(job_id, "done")
    except Exception as exc:
        ctx.logger.exception("tts failed")
        await jobstore.fail(job_id, NAME, exc)


if __name__ == "__main__":
    agent.run()
