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
import re
import shutil
import wave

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


@agent.on_message(model=Verified)
async def on_verified(ctx: Context, sender: str, msg: Verified):
    job_id = msg.job_id
    try:
        await jobstore.status(job_id, "tts")
        scripts = await jobstore.get(job_id, "scripts")
        text = " ".join(s["text"] for s in scripts[-1]["sentences"])
        reply = await chat.ask(ctx, "TTS", text, timeout=90)
        links = (reply.uris + URL.findall(reply.text)) if reply else []
        if links:
            await jobstore.put(job_id, "outputs", {"kind": "audio_url", "value": links[0]})
            await jobstore.put(job_id, "outputs", {"kind": "audio_source", "value": "bought"})
            await jobstore.event(job_id, NAME, "Audio from the bought TTS agent")
        else:
            if reply is not None:
                await jobstore.event(job_id, NAME, "Bought TTS agent sent no audio link; "
                                     "using `say`", level="warning")
            try:
                AUDIO_DIR.mkdir(parents=True, exist_ok=True)
                path = AUDIO_DIR / f"{job_id}.wav"
                await say_to_file(text, path)
                await jobstore.put(job_id, "outputs",
                                   {"kind": "audio_url", "value": f"/audio/{path.name}"})
                await jobstore.put(job_id, "outputs", {"kind": "audio_source", "value": "say"})
                with wave.open(str(path)) as w:
                    secs = round(w.getnframes() / w.getframerate(), 1)
                await jobstore.put(job_id, "outputs",
                                   {"kind": "audio_duration_sec", "value": secs})
                await jobstore.event(job_id, NAME, "Audio ready (fallback voice)")
            except Exception as exc:  # audio is optional: keep the verified script
                await jobstore.event(job_id, NAME, f"No audio: {exc}", level="warning")
                await jobstore.put(job_id, "outputs", {"kind": "audio_error", "value": str(exc)})
        await jobstore.status(job_id, "done")
    except Exception as exc:
        ctx.logger.exception("tts failed")
        await jobstore.fail(job_id, NAME, exc)


if __name__ == "__main__":
    agent.run()
