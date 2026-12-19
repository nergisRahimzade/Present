import { SectionTitle } from './SectionTitle'
import { VerdictBadge } from './VerdictBadge'

/** Tech claims checked against the dependency files, not just the README. */
export function ReadmeVsCodePanel({ claims, onOpen }) {
  const rows = claims
    .filter((c) => c.type === 'tech')
    .map((c) => ({ claim: c, check: c.checks?.find((k) => k.name === 'readme_vs_code') }))
    .filter((r) => r.check && r.check.result !== 'skipped') // skipped: no dependency file could list it
  const failed = rows.filter((r) => r.check.result === 'fail').length

  return (
    <section className="card pop-in p-6">
      <div className="flex items-baseline justify-between">
        <SectionTitle title="README vs code" sub="Does the code actually do what the README says?" />
        {rows.length > 0 && (
          <span className={`font-mono text-xs ${failed ? 'text-v-contradicted' : 'text-sage'}`}>
            {rows.length - failed}/{rows.length} found in code
          </span>
        )}
      </div>
      {rows.length === 0 ? (
        <p className="mt-4 text-sm text-roast">No tech claims checked yet.</p>
      ) : (
        <ul className="mt-4 grid gap-2">
          {rows.map(({ claim, check }) => {
            const pass = check.result === 'pass'
            return (
              <li key={claim.claim_id} className="well flex items-center justify-between gap-3 px-3.5 py-2.5">
                <div className="min-w-0">
                  <p className="truncate text-sm">{claim.text}</p>
                  <p className="font-mono text-[0.6875rem] text-mocha">
                    <code className={pass ? 'text-sage-deep' : 'text-v-contradicted'}>{check.package}</code>{' '}
                    {pass ? `in ${check.file}` : `not in ${(check.searched ?? ['dependency files']).join(', ')}`}
                  </p>
                </div>
                <VerdictBadge verdict={claim.verdict} onClick={() => onOpen(claim.claim_id)} />
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}

/** Quotes the judge made up (failed the quote check), which the Verifier threw out. */
export function RejectedEvidencePanel({ count, quotes = [] }) {
  return (
    <section className="card pop-in p-6">
      <SectionTitle title="Evidence rejected" sub="Quotes an agent offered that weren’t really in your sources." />
      <div className="mt-3 flex items-end gap-3">
        <p className="font-display text-5xl leading-none tabular-nums">{count}</p>
        <p className="pb-1 text-sm text-roast">
          {count === 1 ? 'quote' : 'quotes'} the judge cited that weren't in your sources
        </p>
      </div>
      {quotes.length > 0 && (
        <ul className="mt-4 grid gap-2">
          {quotes.map((q, i) => (
            <li key={i} className="well px-3.5 py-2.5">
              <p className="font-mono text-xs text-roast line-through decoration-v-contradicted/60">“{q.quote}”</p>
              <p className="mt-1 font-mono text-[0.6875rem] text-mocha">
                best match {q.match_score}/100 (needs 90) · {q.outcome}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
