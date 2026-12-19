import { SectionTitle } from '../components/SectionTitle'
import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { AnglePanel } from '../components/AnglePanel'
import { Bow } from '../components/Bow'
import { AudioCard, CreditsCard } from '../components/Panels'
import { PaperCheckPanel, QAPanel, SlidesPanel } from '../components/PaperPanels'
import { NotFound, Shell } from '../components/Shell'
import { ReadmeVsCodePanel, RejectedEvidencePanel } from '../components/VerifierPanels'
import { VerdictBadge } from '../components/VerdictBadge'
import { USE_MOCK, getEvents, getJob } from '../lib/api'
import { usePoll } from '../lib/usePoll'
import { AGENT_INFO } from '../lib/verdicts'

const STATUS_STYLE = {
  waiting: 'text-mocha',
  working: 'text-gold',
  done: 'text-sage',
  failed: 'text-v-contradicted',
  stopped: 'text-mocha',
}

const isTerminal = (job) => job?.status === 'done' || job?.status === 'failed'

export function ResultsPage() {
  const { id } = useParams()
  return <JobResults key={id} id={id} />
}

function JobResults({ id }) {
  const loadJob = useCallback(() => getJob(id), [id])
  const loadEvents = useCallback(() => getEvents(id), [id])
  const job = usePoll(loadJob, 1000, isTerminal)
  // Fetch the final events once more when the job completes or fails.
  const finished = isTerminal(job.data)
  const stopEvents = useCallback(() => finished, [finished])
  const events = usePoll(loadEvents, 1000, stopEvents)
  const [openClaim, setOpenClaim] = useState(null)

  const j = job.data
  if (job.error?.status === 404) {
    return USE_MOCK
      ? <NotFound title="This job doesn’t exist (demo mode)" detail="Demo mode only has one sample job. Start from the home page to see it." />
      : <NotFound title="Job not found" detail={`There is no job with the id ${id}.`} />
  }
  if (job.error && !j) {
    return (
      <Shell>
        <div className="card mt-10 p-8">
          <h1 className="font-hand text-4xl font-semibold">We couldn't reach the job store.</h1>
          <p className="mt-2 text-roast">{job.error.message}</p>
          <Link to="/" className="mt-4 inline-block text-sage underline">Start over</Link>
        </div>
      </Shell>
    )
  }
  if (!j) return <Shell><p className="label mt-10">Loading your gift…</p></Shell>

  const claim = j.claims.find((c) => c.claim_id === openClaim)
  const lastEvent = (agent) => [...(events.data ?? [])].reverse().find((e) => e.agent === agent)

  return (
    <Shell right={<Link to="/" className="text-sm text-sage hover:underline">New pitch</Link>}>
      <div className="flex flex-wrap items-end justify-between gap-4 pt-4">
        <div>
          <p className="label">
            Gift {j.job_id} · {j.length_sec / 60} min · for {j.audience}
            {j.angle && ` · ${j.angle} angle`}
          </p>
          <h1 className="mt-2 font-sketch text-5xl leading-none font-normal sm:text-6xl">
            {{ done: 'Unwrapped.', failed: 'This gift didn\u2019t make it.' }[j.status] ?? 'Wrapping your talk…'}
          </h1>
        </div>
      </div>

      {j.status === 'failed' && (
        <div role="alert" className="mt-6 rounded-2xl border border-v-contradicted/30 bg-v-contradicted/5 px-5 py-4">
          <p className="font-medium text-v-contradicted">The job stopped: {j.error ?? 'an agent failed'}</p>
          <p className="mt-1 text-sm text-roast">
            Anything finished before the failure is still shown below.{' '}
            <Link to="/" className="text-sage underline">Try again</Link>
          </p>
        </div>
      )}
      {job.error && (
        <p role="status" className="well mt-6 px-4 py-3 text-sm text-roast">
          Lost connection to the job store ({job.error.message}). Retrying every second…
        </p>
      )}

      {j.warnings.map((w) => (
        <p key={w.url} className="well mt-6 px-4 py-3 text-sm text-roast">
          <span className="font-mono text-v-mismatch">Skipped source</span> {w.url}: {w.message}. The job
          continues with your other links.
        </p>
      ))}

      <div className="mt-8 grid gap-6 lg:grid-cols-[18rem_1fr]">
        {/* Live agent view */}
        <aside className="card pop-in h-fit p-5">
          <SectionTitle title="The workshop" sub="Your agents at work: live status of each step." />
          <ul className="mt-4 grid gap-4">
            {j.agents.map((a) => (
              <li key={a.name} className="grid gap-1">
                <div className="flex items-center justify-between">
                  <span className="font-medium">
                    {AGENT_INFO[a.name]?.name ?? a.name}
                    <span className="ml-2 font-mono text-xs text-mocha">{AGENT_INFO[a.name]?.station}</span>
                  </span>
                  <span className={`flex items-center gap-1 font-mono text-xs ${STATUS_STYLE[a.status]}`}>
                    {a.status === 'working' && <span className="steam" aria-hidden>~</span>}
                    {a.status}
                  </span>
                </div>
                <p className={`min-h-[1.25rem] text-xs ${a.status === 'failed' ? 'text-v-contradicted' : 'text-roast'}`}>
                  {a.error ?? lastEvent(a.name)?.message ?? ''}
                </p>
              </li>
            ))}
          </ul>
          <details className="mt-5 border-t border-dashed border-crema pt-4">
            <summary className="label cursor-pointer">Event log ({events.data?.length ?? 0})</summary>
            <ol className="mt-3 grid max-h-60 gap-1.5 overflow-auto font-mono text-[0.6875rem] text-roast">
              {(events.data ?? []).map((e, i) => (
                <li key={i}><span className="text-mocha">{e.agent}</span> {e.message}</li>
              ))}
            </ol>
          </details>
        </aside>

        <div className="grid gap-6">
          {/* Script with verdict badges */}
          <section className="card pop-in p-6 pt-9 sm:p-8 sm:pt-10">
            <span className="ribbon-band" aria-hidden />
            <Bow className="absolute -top-3 right-8 h-7 w-12" />
            <div className="flex items-baseline justify-between">
              <SectionTitle title={`Your talk script${j.script ? ` (draft ${j.script.version})` : ''}`} sub="What you’ll say. Tap a badge to see the source behind each claim." />
              <span className="label">{j.claims.length} claims checked</span>
            </div>
            {!j.script ? (
              <p className="mt-6 text-roast">
                {j.status === 'failed' ? 'No script was written before the job stopped.' : 'The Pitch agent is still writing.'}
              </p>
            ) : (
              <div className="mt-5 grid gap-4 font-display text-xl leading-relaxed">
                {j.script.sentences.map((s) => (
                  <p key={s.sentence_id}>
                    {s.text}{' '}
                    {j.claims.filter((c) => c.sentence_id === s.sentence_id).map((c) => (
                      <span key={c.claim_id} className="mr-1">
                        <VerdictBadge
                          verdict={c.verdict}
                          active={openClaim === c.claim_id}
                          onClick={() => setOpenClaim(openClaim === c.claim_id ? null : c.claim_id)}
                        />
                      </span>
                    ))}
                  </p>
                ))}
              </div>
            )}
          </section>

          {/* Source panel */}
          {claim && <SourcePanel claim={claim} source={j.sources[claim.chunk_id]} onClose={() => setOpenClaim(null)} />}

          <PaperCheckPanel outputs={j.outputs} jobDone={finished} />
          <div className="grid gap-6 md:grid-cols-2">
            <SlidesPanel outputs={j.outputs} jobDone={finished} />
            <QAPanel outputs={j.outputs} jobDone={finished} />
          </div>
          {j.angle_vote && <AnglePanel vote={j.angle_vote} angle={j.angle} />}
          <div className="grid gap-6 md:grid-cols-2">
            <ReadmeVsCodePanel claims={j.claims} onOpen={setOpenClaim} />
            <RejectedEvidencePanel count={j.rejected_evidence} quotes={j.rejected_quotes} />
          </div>
          <div className="grid gap-6 md:grid-cols-2">
            <AudioCard
              url={j.audio_url}
              duration={j.audio_duration_sec}
              target={j.length_sec}
              error={j.audio_error}
              script={j.script}
              jobDone={j.status === 'done'}
            />
            <CreditsCard credits={j.credits} />
          </div>
        </div>
      </div>
    </Shell>
  )
}


function SourcePanel({ claim, source, onClose }) {
  const quote = claim.quote
  const at = source && quote ? source.text.indexOf(quote) : -1
  return (
    <section className="card p-6" aria-live="polite">
      <div className="flex items-start justify-between gap-4">
        <div>
          <VerdictBadge verdict={claim.verdict} withLabel />
          <p className="mt-2 text-sm text-roast">{claim.text}</p>
        </div>
        <button onClick={onClose} className="label hover:text-espresso">Close</button>
      </div>
      {source ? (
        <>
          <blockquote key={claim.claim_id} className="quote-reveal well mt-4 whitespace-pre-wrap px-4 py-3 font-mono text-sm leading-relaxed">
            {at >= 0 ? (
              <>
                {source.text.slice(0, at)}
                <mark className="rounded bg-sage-soft px-0.5 text-espresso">{quote}</mark>
                {source.text.slice(at + quote.length)}
              </>
            ) : (
              source.text
            )}
          </blockquote>
          <a href={source.url} target="_blank" rel="noreferrer" className="mt-3 inline-block font-mono text-xs text-sage hover:underline">
            {source.url}
          </a>
        </>
      ) : (
        <p className="mt-4 text-sm text-roast">No source passage backs this claim.</p>
      )}
    </section>
  )
}
