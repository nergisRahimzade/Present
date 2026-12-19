import { VerdictBadge } from './VerdictBadge'

// Job store outputs may arrive as JSON strings; parse defensively.
const parse = (v) => {
  if (typeof v !== 'string') return v
  try {
    return JSON.parse(v)
  } catch {
    return v
  }
}

const Err = ({ children }) => (
  <p className="mt-4 rounded-lg border border-v-contradicted/30 bg-v-contradicted/5 px-3 py-2 text-sm text-v-contradicted">
    {children}
  </p>
)
const Waiting = ({ children }) => <p className="mt-4 text-sm text-roast">{children}</p>

export function PaperCheckPanel({ outputs = {}, jobDone }) {
  const claims = parse(outputs.paper_claims)
  const score = outputs.paper_score != null ? Number(parse(outputs.paper_score)) : null
  const note = outputs.paper_check_note
  return (
    <section className="card pop-in p-6">
      <div className="flex items-baseline justify-between">
        <h2 className="label">Paper check</h2>
        {score != null && !Number.isNaN(score) && <span className="label">{Math.round(score * 100)}% supported</span>}
      </div>
      {note && <Waiting>{note}</Waiting>}
      {Array.isArray(claims) && claims.length > 0 ? (
        <ul className="mt-4 grid gap-3">
          {claims.map((c, i) => (
            <li key={i} className="well px-3.5 py-2.5 text-sm">
              <div className="flex items-start gap-2">
                <VerdictBadge verdict={c.verdict} withLabel />
                <span>{c.claim}</span>
              </div>
              {c.quote && <blockquote className="mt-2 font-mono text-xs text-roast">“{c.quote}”</blockquote>}
              {c.source_url && (
                <a href={c.source_url} target="_blank" rel="noreferrer" className="mt-1 inline-block font-mono text-[0.6875rem] text-sage hover:underline">
                  {c.source_url}
                </a>
              )}
            </li>
          ))}
        </ul>
      ) : (
        !note && <Waiting>{jobDone ? 'No paper check was saved for this job.' : 'The Verifier is checking the paper’s claims.'}</Waiting>
      )}
    </section>
  )
}

export function SlidesPanel({ outputs = {}, jobDone }) {
  const url = outputs.slides_url
  const outline = parse(outputs.slides_outline)
  const error = outputs.slides_error
  return (
    <section className="card pop-in p-6">
      <h2 className="label">Slides · Santa’s Slides</h2>
      {url && (
        <a href={url} target="_blank" rel="noreferrer" className="mt-4 inline-block rounded-full bg-wine px-5 py-2.5 text-sm font-medium text-paper hover:bg-[#65242f]">
          Download the deck (.pptx)
        </a>
      )}
      {!url && outline && (
        <pre className="well mt-4 whitespace-pre-wrap px-3.5 py-2.5 font-mono text-xs">
          {Array.isArray(outline) ? outline.join('\n') : String(outline)}
        </pre>
      )}
      {!url && !outline && error && <Err>Slides unavailable: {error}</Err>}
      {!url && !outline && !error && <Waiting>{jobDone ? 'Slides unavailable.' : 'Slides come after the script is verified.'}</Waiting>}
    </section>
  )
}

export function QAPanel({ outputs = {}, jobDone }) {
  const qs = parse(outputs.judge_questions)
  const error = outputs.judge_error
  return (
    <section className="card pop-in p-6">
      <h2 className="label">Q&amp;A prep · Mock Judge</h2>
      {Array.isArray(qs) && qs.length > 0 ? (
        <ol className="mt-4 grid list-decimal gap-2 pl-5 text-sm">
          {qs.map((q, i) => <li key={i}>{q}</li>)}
        </ol>
      ) : error ? (
        <Err>Q&amp;A prep unavailable: {error}</Err>
      ) : (
        <Waiting>{jobDone ? 'Q&A prep unavailable.' : 'Mock Judge is writing five hard questions.'}</Waiting>
      )}
    </section>
  )
}
