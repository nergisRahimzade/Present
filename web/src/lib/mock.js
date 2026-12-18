// A fake job so the website works before the job store exists.
// The shape follows docs/PROJECT_OVERVIEW.md. Fields marked "ASSUMED" are not in
// the design doc yet; agree them with the Integration lead.

export const MOCK_JOB_ID = 'demo'

const START = Date.now()
const elapsed = () => (Date.now() - START) / 1000

// [seconds after page load, agent, message]
const TIMELINE = [
  [0.5, 'scraper', 'Received JobRequest with 3 URLs'],
  [1.5, 'scraper', 'Fetched README and requirements.txt from GitHub'],
  [2.5, 'scraper', 'demo.present.dev returned an empty page, skipping it'],
  [3.5, 'scraper', 'Brief ready: 14 chunks'],
  [4.5, 'pitch', 'Writing a 60 s script for judges'],
  [6, 'pitch', 'Draft v1 ready: 6 sentences'],
  [7, 'verifier', 'Extracted 9 claims'],
  [8.5, 'verifier', 'Rejected 1 quote that was not in the source'],
  [9.5, 'verifier', 'v1 groundedness 62%, sending 2 claims back'],
  [11, 'pitch', 'Rewrote sentences s3, s5'],
  [12.5, 'verifier', 'v2 groundedness 89%'],
  [14, 'tts', 'Audio ready (58 s)'],
]

const AGENTS = ['scraper', 'pitch', 'verifier', 'tts']
const LAST_STEP = { scraper: 3.5, pitch: 11, verifier: 12.5, tts: 14 }

function agentStatus(agent, t) {
  const first = TIMELINE.find((e) => e[1] === agent)[0]
  if (t < first) return 'waiting'
  if (t < LAST_STEP[agent]) return 'working'
  return 'done'
}

// ASSUMED: chunk text and URL come back with the job so the source panel can
// show them without another request.
const SOURCES = {
  c1: {
    url: 'https://github.com/nergisRahimzade/Present',
    text: 'Present turns a project\u2019s links into a pitch script and audio where every claim is checked against the sources. Three Fetch.ai agents work as one pipeline.',
  },
  c2: {
    url: 'https://github.com/nergisRahimzade/Present/blob/main/requirements.txt',
    text: 'uagents\nfastapi\nuvicorn\nhttpx\ntrafilatura\nrank_bm25\nnumpy\nrapidfuzz',
  },
  c3: {
    url: 'https://github.com/nergisRahimzade/Present#the-verifier',
    text: 'The Verifier can\u2019t make up its own evidence. Every verdict must quote a real passage, and code checks that the quote exists in the source.',
  },
  c4: {
    url: 'https://github.com/nergisRahimzade/Present#limits',
    text: 'At most 20 claims per script; the judge checks claims in batches of 5. One rewrite pass.',
  },
}

const SCRIPT = [
  { sentence_id: 's1', text: 'Hackathon pitches are written fast, from memory, and nobody checks them.' },
  { sentence_id: 's2', text: 'Present turns your repo and demo links into a pitch where every claim is checked against the sources.' },
  { sentence_id: 's3', text: 'Three Fetch.ai agents scrape, write and verify the script in under a minute.' },
  { sentence_id: 's4', text: 'The Verifier has to quote a real passage, and code checks that the quote exists.' },
  { sentence_id: 's5', text: 'It is built with FastAPI, LangChain and a vector database.' },
  { sentence_id: 's6', text: 'Claims that fail go back for one rewrite, so the final pitch is one you can defend.' },
]

const CLAIMS = [
  { claim_id: 'k1', sentence_id: 's1', type: 'qualitative', verdict: 'not_enough_info', quote: null, chunk_id: null, confidence: 0.3 },
  { claim_id: 'k2', sentence_id: 's2', type: 'feature', verdict: 'supported', quote: 'every claim is checked against the sources', chunk_id: 'c1', confidence: 0.94 },
  { claim_id: 'k3', sentence_id: 's3', type: 'tech', text: 'Built with Fetch.ai agents', checks: [{ name: 'readme_vs_code', result: 'pass', package: 'uagents', file: 'requirements.txt' }], verdict: 'supported', quote: 'Three Fetch.ai agents work as one pipeline', chunk_id: 'c1', confidence: 0.9 },
  { claim_id: 'k4', sentence_id: 's3', type: 'numeric', verdict: 'unverifiable', quote: null, chunk_id: null, confidence: 0.2 },
  { claim_id: 'k5', sentence_id: 's4', type: 'feature', verdict: 'supported', quote: 'Every verdict must quote a real passage, and code checks that the quote exists in the source.', chunk_id: 'c3', confidence: 0.97 },
  { claim_id: 'k6', sentence_id: 's5', type: 'tech', text: 'Built with FastAPI', checks: [{ name: 'readme_vs_code', result: 'pass', package: 'fastapi', file: 'requirements.txt' }], verdict: 'supported', quote: 'fastapi', chunk_id: 'c2', confidence: 0.88 },
  { claim_id: 'k7', sentence_id: 's5', type: 'tech', text: 'Uses LangChain and a vector database', checks: [{ name: 'readme_vs_code', result: 'fail', package: 'langchain', file: null, searched: ['requirements.txt', 'package.json', 'pyproject.toml'] }], verdict: 'contradicted', quote: 'uagents\nfastapi\nuvicorn', chunk_id: 'c2', confidence: 0.85 },
  { claim_id: 'k8', sentence_id: 's6', type: 'feature', verdict: 'supported', quote: 'One rewrite pass.', chunk_id: 'c4', confidence: 0.92 },
  { claim_id: 'k9', sentence_id: 's6', type: 'qualitative', verdict: 'mismatch', quote: 'One rewrite pass.', chunk_id: 'c4', confidence: 0.5 },
].map((c) => ({ ...c, text: c.text ?? SCRIPT.find((s) => s.sentence_id === c.sentence_id).text }))

// Pick a failure to preview with ?mock=fail-agent or ?mock=fail-tts in the URL.
const SCENARIO = new URLSearchParams(location.search).get('mock') ?? 'ok'
const FAIL_AT = { 'fail-agent': 8.5, 'fail-tts': 14 }[SCENARIO] ?? Infinity
const FAILED_AGENT = { 'fail-agent': 'verifier', 'fail-tts': 'tts' }[SCENARIO]
const FAIL_MESSAGE = {
  'fail-agent': 'Verifier crashed: LLM returned invalid JSON twice',
  'fail-tts': 'TTS agent timed out after 60 s',
}[SCENARIO]

export function mockJob() {
  const t = Math.min(elapsed(), SCENARIO === 'fail-agent' ? FAIL_AT : Infinity)
  const failed = elapsed() >= FAIL_AT
  const done = t >= 14
  const agents = AGENTS.map((name) =>
    failed && name === FAILED_AGENT
      ? { name, status: 'failed', error: FAIL_MESSAGE } // ASSUMED: error text per agent
      : { name, status: failed && agentStatus(name, t) === 'working' ? 'stopped' : agentStatus(name, t) },
  )
  return {
    job_id: MOCK_JOB_ID,
    // A failed TTS still ends the job as done: the script is the main result.
    status: failed && FAILED_AGENT !== 'tts' ? 'failed' : done ? 'done' : 'running',
    error: failed && FAILED_AGENT !== 'tts' ? FAIL_MESSAGE : null,
    urls: [
      'https://github.com/nergisRahimzade/Present',
      'https://demo.present.dev',
      'https://docs.present.dev',
    ],
    length_sec: 60,
    audience: 'judges',
    // ASSUMED (P2 add-on): angle proposals, votes and the winner. If the add-on is
    // cut, send angle_vote: null and angle: "technical"; the panel says so.
    angle: t >= 4.5 ? 'demo-first' : null,
    angle_vote:
      t >= 4.5
        ? {
            proposals: [
              { agent: 'pitch', angle: 'technical', reason: 'Lead with the 3-agent pipeline and the verifier layers' },
              { agent: 'verifier', angle: 'demo-first', reason: 'The sources best support what the demo shows, not the roadmap' },
              { agent: 'persona', angle: 'demo-first', reason: 'Judges want to see it work in the first 20 seconds' },
            ],
            votes: [
              { voter: 'pitch', choice: 'technical' },
              { voter: 'verifier', choice: 'demo-first' },
              { voter: 'persona', choice: 'demo-first' },
            ],
            winner: 'demo-first',
          }
        : null,
    // ASSUMED: per-agent status, so the live view doesn't have to derive it from events.
    agents,
    // ASSUMED: scrape warnings per URL.
    warnings: t >= 2.5 ? [{ url: 'https://demo.present.dev', message: 'Page was empty after cleaning (JS-heavy site)' }] : [],
    script: t >= 6 ? { version: t >= 11 ? 2 : 1, sentences: SCRIPT } : null,
    claims: t >= 9.5 ? CLAIMS : [],
    sources: SOURCES,
    rejected_evidence: t >= 8.5 ? 1 : 0,
    // ASSUMED: the quotes the quote check threw out, for the counter's detail view.
    rejected_quotes:
      t >= 8.5
        ? [{ claim_id: 'k4', quote: 'scrapes, writes and verifies in 45 seconds', chunk_id: 'c1', match_score: 41, outcome: 'unverifiable after retry' }]
        : [],
    score_v1: t >= 9.5 ? 0.62 : null,
    score_v2: t >= 12.5 ? 0.89 : null,
    // Mock has no audio file; the player falls back to the browser voice.
    audio_url: done && !failed ? '' : null,
    audio_duration_sec: done && !failed ? 58 : null,
    audio_error: failed && FAILED_AGENT === 'tts' ? FAIL_MESSAGE : null,
    credits: [
      { agent: 'TTS agent (TBD)', creator: 'creator TBD', role: 'Reads the final script aloud' },
      { agent: 'Persona voter (TBD)', creator: 'creator TBD', role: 'Votes on the pitch angle (add-on)' },
    ],
  }
}

export function mockEvents() {
  const t = elapsed()
  const timeline = TIMELINE.filter((e) => e[0] < FAIL_AT || e[1] !== FAILED_AGENT)
  if (t >= FAIL_AT) timeline.push([FAIL_AT, FAILED_AGENT, FAIL_MESSAGE])
  const cutoff = SCENARIO === 'fail-agent' ? Math.min(t, FAIL_AT) : t
  return timeline.filter((e) => e[0] <= cutoff).map(([s, agent, message]) => ({
    agent,
    message,
    ts: new Date(START + s * 1000).toISOString(),
  }))
}
