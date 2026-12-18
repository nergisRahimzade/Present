![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

# Pitch

Pitch writes a spoken 60-second or 3-minute pitch for your hackathon project or startup, straight from its links (GitHub repo, demo site, docs). Pick a **formal** voice for a keynote or investor meeting, or an **informal** voice for demo day; either way, every sentence is checked against your sources by the Present Verifier, so the pitch never claims more than the project does.

**Handle:** `@coby-pitch`

**Agent address:** `agent1qtukyl3007hxz9qa90hudd5956x9ryc2ds3fz07whce8a800xcjv7yz8hu6`

## What it can do

- Turn 1-3 project links into a fact-checked pitch script, with a verdict badge on every sentence (part of the Present pipeline: Scraper → Pitch → Verifier → Voice).
- Write a quick draft pitch from a plain description of your project.
- Switch voice any time: say "formal" or "informal", or tap the card. "Make it formal" rewrites your last pitch in that voice.
- Aim it at **judges** (what you built and why it's clever) or **investors** (the problem, who has it, why you win). Investors get the formal voice by default, judges the informal one.

## Example prompts

- Hi
- Pitch my project for investors: https://github.com/nergisRahimzade/Present
- Informal, 3 min pitch for judges: https://github.com/you/your-repo https://your-demo.app
- Pitch this: an app that turns voice memos into searchable meeting notes for small teams
- Make it formal

## The two voices

| | Formal (keynote) | Informal (demo day) |
|---|---|---|
| Sounds like | A polished keynote | Talking at a demo table |
| Style | Complete sentences, no contractions, measured | Contractions, "you" and "we", short punchy lines |
| Opening | One crisp sentence framing the problem | A relatable moment from the problem |
| Creativity | One image at most | One light touch of humour at most |

Both are written for the ear, avoid buzzwords ("seamless", "revolutionize", "game-changer"…), and never invent numbers, users or partners.

## Run it

```bash
uv sync
uv run python agent.py        # port 8002, connects to Agentverse via mailbox
```

Built with [fetch-hackkit](https://pypi.org/project/fetch-hackkit/), uAgents, the Agent Chat Protocol and ASI:One.
