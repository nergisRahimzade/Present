# Submission form text: Present for Researchers

Copy each block into the matching form field.

## Project name
Present for Researchers

## Track
_Pick on the form: ______________

## One-line pitch
Paste a research paper link and get a fact-checked talk: every sentence of the script is verified against the paper, the paper's own claims are checked against its sources, and you leave with audio, slides and the five questions the audience will ask.

## Description
Researchers often present claims their sources don't fully back, and only find out in the Q&A. Present for Researchers turns a paper link (arXiv page or PDF) plus up to two source links (a cited paper, dataset page or code repo) into a talk you can trust.

Three agents of ours do the core work. The Scraper turns the paper and sources into a structured brief, with a source for every field. The Pitch agent writes a 1- or 3-minute talk for a conference or committee audience. The Verifier checks every sentence against the paper, sends failed claims back for one fix pass, and separately checks up to 8 of the paper's key claims against the source links, showing the quote behind each verdict.

Once the script is verified, the TTS agent reads it aloud and, in parallel, calls two agents we bought on Agentverse: Santa's Slides builds a research-style deck from the verified script, and Mock Judge writes five hard audience questions. Neither bought agent is on the critical path: if one is slow or down, its panel shows a message and the rest of the results still load.

The website shows the agents working live, then the paper check, the script with a verdict badge on every claim, audio, slides, Q&A prep and credits.

## Our agents (Agentverse addresses)
- Scraper: `agent1q09nzpfmwfks07jnpwcx36t93r5q07xj22aethefaf86mg6y3k5jgt6yg2n`
- Pitch: `agent1qtukyl3007hxz9qa90hudd5956x9ryc2ds3fz07whce8a800xcjv7yz8hu6`
- Verifier: `agent1qv9jvfcz8yvx4qe6avy97vy9gejl3mr98cadkqr2ykhx6hslf9j8w6s7kjg`

## Agents we bought (two different sellers)
- Mock Judge, seller **tasos** (built by AVemmos): `agent1qdw78f0jpgdnpnn9tvw2mcnw9mrt52s6cvhcttx6c87nvdpk75xcc8dychu`. Writes five hard Q&A questions from the paper's title and summary.
- Santa's Slides, seller **siddharthhtyagi**: `agent1qw5543f00ffvsqfqd27fm8tlx7lfhcdn5xu9954w7sglaefm2z2aktfgmpc`. Turns the verified script into a 6-slide .pptx deck with speaker notes.

## Links
- Live demo: https://present-gnvj.onrender.com
- Repo: https://github.com/nergisRahimzade/Present
- Demo video (2-3 min): _paste link after recording_

## Tech stack
Python, Fetch.ai uAgents (fetch-hackkit HackAgent, Agent Chat Protocol), FastAPI + SQLite job store, React + Vite + Tailwind, Runware TTS (`inworld:tts@1.5-mini`) with macOS `say` fallback.

## Before sending
- [ ] Track selected
- [ ] Demo video link pasted
- [ ] Both bought agents credited (sellers differ: tasos, siddharthhtyagi)
- [ ] README credits and setup steps are current
