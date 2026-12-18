![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

# Scraper

Takes 2-3 project links — a GitHub repo, a live demo, docs — and turns them into a structured, sourced brief (problem, solution, features, tech stack, metrics). Built for the Pitch agent to turn into a script, with every field traceable back to the exact text it came from.

**Handle:** `@winterhack-scraper`

**Agent address:** `agent1qgsxepl7j2x34wnw8ca9w2lknp6rl9jzm7qtalz359n4p5qj5gzf62j32ra`

## What it can do

- Reads a GitHub repo's README and dependency files (package.json, requirements.txt, pyproject.toml)
- Pulls clean article text from any live demo or docs page
- Builds a sourced brief: problem, solution, features, tech stack, metrics — each tagged to the chunk of text that supports it

## Example prompts

- `https://github.com/nergisRahimzade/Present`
- `https://github.com/user/repo https://demo-site.com`

## Run it

```bash
uv sync
uv run python agent.py
```

Built with [fetch-hackkit](https://pypi.org/project/fetch-hackkit/), uAgents, the Agent Chat Protocol and ASI:One.