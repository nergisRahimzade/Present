// The only place the website talks to the backend (the job store).
// Never call agents from here.
import { MOCK_JOB_ID, mockEvents, mockJob } from './mock'

const USE_MOCK = import.meta.env.VITE_USE_MOCK !== 'false'
const BASE = '/api' // proxied to the job store in vite.config.js

async function request(path, options) {
  const res = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...options,
  })
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`)
  return res.json()
}

/** POST /jobs -> { job_id } */
export async function createJob({ urls, length_sec, audience }) {
  if (USE_MOCK) return { job_id: MOCK_JOB_ID }
  return request('/jobs', {
    method: 'POST',
    body: JSON.stringify({ urls, length_sec, audience }),
  })
}

/** GET /jobs/{id} -> status, script, claims, scores, audio URL */
export async function getJob(id) {
  if (USE_MOCK) return mockJob()
  return request(`/jobs/${encodeURIComponent(id)}`)
}

/** GET /jobs/{id}/events -> [{ agent, message, ts }] */
export async function getEvents(id) {
  if (USE_MOCK) return mockEvents()
  return request(`/jobs/${encodeURIComponent(id)}/events`)
}
