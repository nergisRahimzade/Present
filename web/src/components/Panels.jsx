import { SectionTitle } from './SectionTitle'
import { useEffect, useState } from 'react'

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
      <SectionTitle title="Audio" sub="Your verified script, read aloud." />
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
      <SectionTitle title="Credits" sub="The agents behind this result, and who built them." />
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
