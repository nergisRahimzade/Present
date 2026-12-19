// A fake job so the website works before the job store exists.
// The shape follows docs/PROJECT_OVERVIEW.md. Fields marked "ASSUMED" are not in
// the design doc yet; agree them with the Integration lead.

export const MOCK_JOB_ID = 'demo'

const START = Date.now()
const elapsed = () => (Date.now() - START) / 1000

// [seconds after page load, agent, message]
const TIMELINE = [
  [0.5, 'scraper', 'Received JobRequest with 2 URLs'],
  [1.5, 'scraper', 'Read arxiv.org/html/1706.03762 (Attention Is All You Need)'],
  [2.5, 'scraper', 'Read the tensor2tensor code repo as a source'],
  [3.5, 'scraper', 'Brief ready: title, abstract, method, results, limitations'],
  [4.5, 'pitch', 'Writing a 60 s talk for a conference audience'],
  [5.5, 'verifier', 'Checking 4 paper claims against the code repo'],
  [6, 'pitch', 'Draft v1 ready: 6 sentences'],
  [7, 'verifier', 'Extracted 8 claims from the script'],
  [8.5, 'verifier', 'Rejected 1 quote that was not in the source'],
  [9.5, 'verifier', 'Draft v1: 2 claims failed, sending them back'],
  [11, 'pitch', 'Rewrote sentences s4, s5'],
  [12.5, 'verifier', 'Draft v2 checked. Paper check: 3 of 4 supported'],
  [13, 'tts', 'Asked Santa\u2019s Slides and Mock Judge'],
  [14, 'tts', 'Audio, slides and Q&A ready'],
]

const AGENTS = ['scraper', 'pitch', 'verifier', 'tts']
const LAST_STEP = { scraper: 3.5, pitch: 11, verifier: 12.5, tts: 14 }

function agentStatus(agent, t) {
  const first = TIMELINE.find((e) => e[1] === agent)[0]
  if (t < first) return 'waiting'
  if (t < LAST_STEP[agent]) return 'working'
  return 'done'
}

const PAPER = 'https://arxiv.org/abs/1706.03762'
const REPO = 'https://github.com/tensorflow/tensor2tensor'

// Chunk text and URL come back with the job so the source panel can show them.
const SOURCES = {
  c1: {
    url: 'https://arxiv.org/html/1706.03762',
    text: 'We propose a new simple network architecture, the Transformer, based solely on attention mechanisms, dispensing with recurrence and convolutions entirely.',
  },
  c2: {
    url: 'https://arxiv.org/html/1706.03762',
    text: 'Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU. On the WMT 2014 English-to-French translation task, our model establishes a new single-model state-of-the-art BLEU score of 41.8 after training for 3.5 days on eight GPUs.',
  },
  c3: {
    url: 'https://arxiv.org/html/1706.03762',
    text: 'We trained our models on one machine with 8 NVIDIA P100 GPUs. The big models were trained for 300,000 steps (3.5 days).',
  },
  c4: {
    url: REPO,
    text: 'Tensor2Tensor, or T2T for short, is a library of deep learning models and datasets. T2T was developed by researchers and engineers in the Google Brain team. Dependencies: tensorflow, numpy, gym, sympy.',
  },
}

const SCRIPT = [
  { sentence_id: 's1', text: 'Sequence models have long relied on recurrence, which makes them slow to train.' },
  { sentence_id: 's2', text: 'We propose the Transformer, an architecture based solely on attention, with no recurrence or convolutions.' },
  { sentence_id: 's3', text: 'It reaches 28.4 BLEU on WMT 2014 English-to-German and 41.8 BLEU on English-to-French.' },
  { sentence_id: 's4', text: 'The big model trained in 3.5 days on eight P100 GPUs.' },
  { sentence_id: 's5', text: 'It is implemented in TensorFlow in the tensor2tensor library, and beats every model ever published on all tasks.' },
  { sentence_id: 's6', text: 'One limitation: we only evaluate on text, so other modalities remain open.' },
]

const CLAIMS = [
  { claim_id: 'k1', sentence_id: 's1', type: 'qualitative', verdict: 'not_enough_info', quote: null, chunk_id: null, confidence: 0.3 },
  { claim_id: 'k2', sentence_id: 's2', type: 'feature', verdict: 'supported', quote: 'based solely on attention mechanisms, dispensing with recurrence and convolutions entirely', chunk_id: 'c1', confidence: 0.96 },
  { claim_id: 'k3', sentence_id: 's3', type: 'numeric', text: '28.4 BLEU on WMT 2014 English-to-German', verdict: 'supported', quote: 'Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task', chunk_id: 'c2', confidence: 0.97 },
  { claim_id: 'k4', sentence_id: 's3', type: 'numeric', text: '41.8 BLEU on English-to-French', verdict: 'supported', quote: 'new single-model state-of-the-art BLEU score of 41.8', chunk_id: 'c2', confidence: 0.95 },
  { claim_id: 'k5', sentence_id: 's4', type: 'numeric', verdict: 'supported', quote: 'We trained our models on one machine with 8 NVIDIA P100 GPUs', chunk_id: 'c3', confidence: 0.93 },
  { claim_id: 'k6', sentence_id: 's5', type: 'tech', text: 'Implemented in TensorFlow (tensor2tensor)', checks: [{ name: 'readme_vs_code', result: 'pass', package: 'tensorflow', file: 'setup.py' }], verdict: 'supported', quote: 'Dependencies: tensorflow', chunk_id: 'c4', confidence: 0.9 },
  { claim_id: 'k7', sentence_id: 's5', type: 'qualitative', text: 'Beats every model ever published on all tasks', verdict: 'contradicted', quote: 'improving over the existing best results, including ensembles, by over 2 BLEU', chunk_id: 'c2', confidence: 0.82 },
  { claim_id: 'k8', sentence_id: 's6', type: 'qualitative', verdict: 'unverifiable', quote: null, chunk_id: null, confidence: 0.25 },
].map((c) => ({ ...c, text: c.text ?? SCRIPT.find((s) => s.sentence_id === c.sentence_id).text }))

// Outputs the Verifier and the bought agents write (see PaperPanels.jsx).
const PAPER_CLAIMS = [
  { claim: 'The Transformer is based solely on attention, with no recurrence or convolutions.', verdict: 'supported', quote: 'Tensor2Tensor, or T2T for short, is a library of deep learning models', source_url: REPO, reasoning: 'The repo implements the attention-only model.' },
  { claim: 'The reference implementation is released as open source.', verdict: 'supported', quote: 'T2T was developed by researchers and engineers in the Google Brain team.', source_url: REPO, reasoning: 'Public repo from the authors\u2019 team.' },
  { claim: 'It is implemented in TensorFlow.', verdict: 'supported', quote: 'Dependencies: tensorflow, numpy, gym, sympy.', source_url: REPO, reasoning: 'TensorFlow is a listed dependency.' },
  { claim: 'Training took 3.5 days on 8 P100 GPUs.', verdict: 'unverifiable', quote: '', source_url: REPO, reasoning: 'The code repo doesn\u2019t state training time or hardware.' },
]
const SLIDES_OUTLINE = [
  '1. Why recurrence is the bottleneck',
  '2. The Transformer: attention only',
  '3. Multi-head self-attention',
  '4. Results: 28.4 BLEU EN-DE, 41.8 BLEU EN-FR',
  '5. Training cost: 3.5 days on 8 P100s',
  '6. Limitation and next steps',
]
const JUDGE_QUESTIONS = [
  'How much of the BLEU gain comes from attention itself versus the larger model and longer training?',
  'Self-attention is quadratic in sequence length. How does the model scale to long documents?',
  'Why do you need positional encodings at all, and did learned ones work as well as sinusoidal ones?',
  'Would the results hold on low-resource language pairs, where recurrent models are more data-efficient?',
  'What does the comparison look like at equal training compute, not equal wall-clock time?',
]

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
    urls: [PAPER, REPO],
    length_sec: 60,
    audience: 'conference',
    // No angle vote in the paper version: the panel is hidden when this is null.
    angle: null,
    angle_vote: null,
    // ASSUMED: per-agent status, so the live view doesn't have to derive it from events.
    agents,
    // ASSUMED: scrape warnings per URL.
    warnings: [],
    script: t >= 6 ? { version: t >= 11 ? 2 : 1, sentences: SCRIPT } : null,
    claims: t >= 9.5 ? CLAIMS : [],
    sources: SOURCES,
    rejected_evidence: t >= 8.5 ? 1 : 0,
    // ASSUMED: the quotes the quote check threw out, for the counter's detail view.
    rejected_quotes:
      t >= 8.5
        ? [{ claim_id: 'k8', quote: 'we plan to extend the Transformer to images, audio and video', chunk_id: 'c1', match_score: 41, outcome: 'unverifiable after retry' }]
        : [],
    // Mock has no audio file; the player falls back to the browser voice.
    audio_url: done && !failed ? '' : null,
    audio_duration_sec: done && !failed ? 58 : null,
    audio_error: failed && FAILED_AGENT === 'tts' ? FAIL_MESSAGE : null,
    outputs: {
      ...(t >= 12.5 ? { paper_claims: PAPER_CLAIMS, paper_score: 0.75 } : {}),
      ...(done && !failed ? { slides_outline: SLIDES_OUTLINE, judge_questions: JUDGE_QUESTIONS } : {}),
      ...(failed && FAILED_AGENT === 'tts' ? { slides_error: FAIL_MESSAGE, judge_error: FAIL_MESSAGE } : {}),
    },
    credits: [
      { agent: 'Mock Judge', creator: 'tasos (built by AVemmos)', role: 'Asks the five hard Q&A questions' },
      { agent: 'Santa\u2019s Slides', creator: 'siddharthhtyagi', role: 'Makes the slide deck from the verified script' },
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
