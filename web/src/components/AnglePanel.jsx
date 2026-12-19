import { SectionTitle } from './SectionTitle'
import { AGENT_INFO } from '../lib/verdicts'

/** P2 add-on: three agents propose a pitch angle and vote; the winner goes to the Pitch agent. */
export function AnglePanel({ vote, angle }) {
  if (!vote) {
    return (
      <section className="card pop-in p-6">
        <SectionTitle title="How the agents decided" sub="Which angle the talk takes, and how each agent voted." />
        <p className="mt-4 text-sm text-roast">
          {angle ? `No vote this time, so the pitch used the default angle: ${angle}.` : 'The agents haven\u2019t voted on an angle yet.'}
        </p>
      </section>
    )
  }
  const tally = (a) => vote.votes.filter((v) => v.choice === a).length
  const voters = (a) => vote.votes.filter((v) => v.choice === a).map((v) => AGENT_INFO[v.voter]?.name ?? v.voter)

  return (
    <section className="card pop-in p-6">
      <div className="flex items-baseline justify-between">
        <SectionTitle title="How the agents decided" sub="Which angle the talk takes, and how each agent voted." />
        <span className="font-mono text-xs text-[#8a6f3e]">
          winner: {vote.winner} ({tally(vote.winner)} of {vote.votes.length})
        </span>
      </div>
      <ul className="mt-4 grid gap-3 md:grid-cols-3">
        {vote.proposals.map((p) => {
          const won = p.angle === vote.winner
          return (
            <li
              key={p.agent}
              className={`well flex flex-col gap-2 px-4 py-3.5 ${won ? 'ring-2 ring-gold' : ''}`}
            >
              <span className="label">{AGENT_INFO[p.agent]?.name ?? p.agent} proposes</span>
              <span className="font-display text-xl">{p.angle}</span>
              <p className="text-sm text-roast">{p.reason}</p>
              <p className="mt-auto font-mono text-[0.6875rem] text-mocha">
                {tally(p.angle)} vote{tally(p.angle) === 1 ? '' : 's'}
                {voters(p.angle).length > 0 && `: ${voters(p.angle).join(', ')}`}
              </p>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
