import { useEffect, useState } from 'react'
import { VERDICTS } from '../lib/verdicts'
import { Bow } from './Bow'

const pct = (x) => (x == null ? '–' : `${Math.round(x * 100)}%`)

/** Groundedness before and after the fix loop, plus the verdict mix. */
export function ScoreCard({ v1, v2, claims }) {
  const counts = Object.keys(VERDICTS).map((k) => [k, claims.filter((c) => c.verdict === k).length])
  const total = claims.length
  const delta = v1 != null && v2 != null ? Math.round((v2 - v1) * 100) : null
  return (
    <section className="card pop-in p-6">
      <h2 className="label flex items-center gap-2">Groundedness <Bow className="h-5 w-8" /></h2>
      <div className="mt-3 flex items-end gap-4">
        <ScoreNum label="Draft v1" value={pct(v1)} />
        <span className="pb-3 font-mono text-mocha" aria-hidden>→</span>
        <ScoreNum label="After fix" value={pct(v2)} accent />
        {delta != null && (
          <span className="mb-3 rounded-full bg-gold/15 px-2 py-0.5 font-mono text-xs text-[#8a6f3e]">
            {delta >= 0 ? '+' : ''}{delta} pts
          </span>
        )}
      </div>
      {total > 0 ? (
        <>
          <div className="well mt-5 flex h-2.5 overflow-hidden" role="img" aria-label="Verdict mix">
            {counts.map(([k, n]) =>
              n ? <span key={k} style={{ width: `${(n / total) * 100}%`, background: VERDICTS[k].color }} /> : null,
            )}
          </div>
          <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-roast">
            {counts.map(([k, n]) => (
              <li key={k} className="flex items-center gap-1.5">
                <span className="size-2 rounded-full" style={{ background: VERDICTS[k].color }} />
                {VERDICTS[k].label} {n}
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="mt-4 text-sm text-roast">Scores appear once the Verifier has checked the draft.</p>
      )}
    </section>
  )
}

function ScoreNum({ label, value, accent }) {
  return (
    <div>
      <p className="label">{label}</p>
      <p className={`font-display text-5xl leading-none tabular-nums ${accent ? 'text-gold' : 'text-roast'}`}>{value}</p>
    </div>
  )
}

/**
 * TTS audio with actual vs target length. If TTS failed or there's no file,
 * the script can still be read aloud with the browser's own voice.
 */
export function AudioCard({ url, duration, target, error, script, jobDone }) {
  const [speaking, setSpeaking] = useState(false)
  const canSpeak = typeof window !== 'undefined' && 'speechSynthesis' in window
  useEffect(() => () => canSpeak && speechSynthesis.cancel(), [canSpeak])

  const speak = () => {
    if (speaking) {
      speechSynthesis.cancel()
      setSpeaking(false)
      return
    }
    const u = new SpeechSynthesisUtterance(script.sentences.map((s) => s.text).join(' '))
    u.rate = 1.05
    u.onend = () => setSpeaking(false)
    speechSynthesis.speak(u)
    setSpeaking(true)
  }
  const off = duration != null ? duration - target : null

  return (
    <section className="card pop-in p-6">
      <h2 className="label">Audio</h2>
      {error && (
        <p className="mt-4 rounded-lg border border-v-contradicted/30 bg-v-contradicted/5 px-3 py-2 text-sm text-v-contradicted">
          Voice agent failed: {error}. Your verified script is still below.
        </p>
      )}
      {url && <audio controls src={url} className="mt-4 w-full" />}
      {duration != null && (
        <p className="mt-3 font-mono text-xs text-roast">
          {duration}s <span className="text-mocha">of {target}s target</span>
          {off !== 0 && <span className="text-mocha"> ({off > 0 ? '+' : ''}{off}s)</span>}
        </p>
      )}
      {!url && !error && !jobDone && <p className="mt-4 text-sm text-roast">Audio comes after the script is verified.</p>}
      {script && canSpeak && (jobDone || error) && !url && (
        <button
          type="button"
          onClick={speak}
          className="mt-4 rounded-full border border-sage/40 px-4 py-2 text-sm text-sage transition hover:bg-sage-soft"
        >
          {speaking ? 'Stop' : 'Read it with the browser voice'}
        </button>
      )}
    </section>
  )
}

export function CreditsCard({ credits }) {
  return (
    <section className="card pop-in p-6">
      <h2 className="label">Credits</h2>
      <ul className="mt-4 grid gap-3 text-sm">
        {credits.map((c) => (
          <li key={c.agent} className="well px-3.5 py-2.5">
            <span className="font-medium">{c.agent}</span> <span className="text-mocha">by {c.creator}</span>
            <p className="text-roast">{c.role}</p>
          </li>
        ))}
      </ul>
      <p className="mt-3 font-mono text-[0.6875rem] text-mocha">Bought on the Agentverse marketplace</p>
    </section>
  )
}
