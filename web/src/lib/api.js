// The only place the website talks to the backend (the job store).
// Never call agents from here.
import { MOCK_JOB_ID, mockEvents, mockJob } from './mock'

export const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false'
// Dev: '/api' is proxied to the job store (vite.config.js).
// Production build: set VITE_API_URL to the deployed job store, e.g. https://present-api.onrender.com
const BASE = (import.meta.env.VITE_API_URL || '/api').replace(/\/$/, '')

async function request(path, options) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) throw Object.assign(new Error(`${res.status} ${res.statusText}`), { status: res.status })
  return res.json()
}

/** POST /jobs -> { job_id } */
export async function createJob({ urls, length_sec, audience }) {
  if (USE_MOCK) return { job_id: MOCK_JOB_ID }
  const res = await request('/jobs', {
    method: 'POST',
    body: JSON.stringify({ urls, length_sec, audience }),
  })
  if (!res?.job_id) throw new Error('job store did not return a job_id')
  return res
}

const AGENTS = ['scraper', 'pitch', 'verifier', 'tts']

/**
 * Fills in anything the job store leaves out, so a partial response renders
 * instead of crashing. If the store doesn't send per-agent status, it is
 * worked out from the events: an agent with events is "working", and it is
 * "done" once a later agent has started. See docs/WEB_API.md.
 */
export function normalizeJob(raw, events = []) {
  const j = raw ?? {}
  const seen = new Set(events.map((e) => e.agent))
  const lastStarted = Math.max(-1, ...AGENTS.map((a, i) => (seen.has(a) ? i : -1)))
  const derived = AGENTS.map((name, i) => {
    const failed = events.some((e) => e.agent === name && e.level === 'error')
    if (failed) return { name, status: 'failed', error: events.findLast((e) => e.agent === name)?.message }
    if (!seen.has(name)) return { name, status: 'waiting' }
    if (i < lastStarted || j.status === 'done') return { name, status: 'done' }
    return { name, status: j.status === 'failed' ? 'stopped' : 'working' }
  })
  return {
    status: 'running',
    urls: [],
    agents: derived,
    warnings: [],
    script: null,
    claims: [],
    sources: {},
    rejected_evidence: 0,
    rejected_quotes: [],
    audio_url: null,
    audio_duration_sec: null,
    audio_error: null,
    credits: [],
    angle: null,
    angle_vote: null,
    error: null,
    ...j,
  }
}

/** GET /jobs/{id} -> status, script, claims, scores, audio URL */
const notFound = () => Object.assign(new Error('Job not found'), { status: 404 })

export async function getJob(id) {
  if (USE_MOCK) {
    if (id !== MOCK_JOB_ID) throw notFound()
    return mockJob()
  }
  const [job, events] = await Promise.all([
    request(`/jobs/${encodeURIComponent(id)}`),
    getEvents(id).catch(() => []),
  ])
  return normalizeJob(job, events)
}

/** GET /jobs/{id}/events -> [{ agent, message, ts }] */
export async function getEvents(id) {
  if (USE_MOCK) {
    if (id !== MOCK_JOB_ID) throw notFound()
    return mockEvents()
  }
  const res = await request(`/jobs/${encodeURIComponent(id)}/events`)
  return Array.isArray(res) ? res : (res.events ?? [])
}
