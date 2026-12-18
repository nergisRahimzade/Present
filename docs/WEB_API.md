# What the website reads from the job store

The website calls only these routes (through the `/api` proxy in `web/vite.config.js`).
Fields marked *optional* can be left out: `web/src/lib/api.js` fills in a default,
so the page still renders. Turn the real API on with `VITE_USE_MOCK=false npm run dev`.

## `POST /jobs`

Request: `{ "urls": [str], "length_sec": 60 | 180, "audience": "judges" | "investors", "tone": "formal" | "informal" | "custom:<who to sound like>" }`

`tone` is optional; a custom voice looks like `"custom:a 20-year-old researcher"`. Left out, investors get the formal voice and judges the informal one. The voice used is in `script.tone`.
Response: `{ "job_id": str }` (required)

## `GET /jobs/{id}/events`

A list (or `{ "events": [...] }`) of `{ agent, message, ts, level? }`.
`agent` is `scraper | pitch | verifier | tts`. Set `level: "error"` on the event that
reports a failure; the website then marks that agent as failed.

## `GET /jobs/{id}`

| Field | Type | Needed for |
|---|---|---|
| `job_id`, `length_sec`, `audience` | | header |
| `status` | `running \| done \| failed` | polling stops on done/failed |
| `error` | str, optional | banner when `status` is failed |
| `agents` | `[{ name, status, error? }]`, optional | live view; worked out from events if missing. Status: `waiting \| working \| done \| failed` |
| `warnings` | `[{ url, message }]`, optional | skipped-URL notice |
| `script` | `{ version, sentences: [{ sentence_id, text }] }` or null | script |
| `claims` | `[{ claim_id, sentence_id, text, type, verdict, quote, chunk_id, confidence, checks? }]` | badges, score bar |
| `claims[].checks` | `[{ name: "readme_vs_code", result: "pass" \| "fail", package, file, searched? }]`, optional | README vs code panel |
| `sources` | `{ [chunk_id]: { url, text } }` | source panel with the quote highlighted |
| `rejected_evidence` | int | evidence-rejected counter |
| `rejected_quotes` | `[{ claim_id, quote, match_score, outcome }]`, optional | counter detail |
| `audio_url`, `audio_duration_sec` | | audio player |
| `audio_error` | str, optional | TTS failed message + browser-voice fallback |
| `credits` | `[{ agent, creator, role }]` | credits panel |
| `angle`, `angle_vote` | `{ proposals: [{ agent, angle, reason }], votes: [{ voter, choice }], winner }`, optional | "How the agents decided" |

Verdicts: `supported | contradicted | mismatch | not_enough_info | unverifiable`.

The FastAPI app needs no CORS setup in dev, because Vite proxies `/api/*` to
`JOBSTORE_URL` (default `http://localhost:8000`).
