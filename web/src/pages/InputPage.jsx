import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Segmented } from '../components/Segmented'
import { Shell } from '../components/Shell'
import { SlotWord } from '../components/SlotWord'
import { StarBorder } from '../components/StarBorder'
import { createJob } from '../lib/api'

const HERO_WORDS = ['sourced', 'quoted', 'checked', 'proven']
const FIELDS = [
  { key: 'paper', label: 'Your paper link', placeholder: 'https://arxiv.org/abs/1706.03762 or a .pdf link', required: true },
  { key: 'src1', label: 'Source link (optional)', placeholder: 'Cited paper, dataset page or code repo', required: false },
  { key: 'src2', label: 'Source link (optional)', placeholder: 'Cited paper, dataset page or code repo', required: false },
]

const isUrl = (s) => {
  try {
    return ['http:', 'https:'].includes(new URL(s).protocol)
  } catch {
    return false
  }
}

export function InputPage() {
  const navigate = useNavigate()
  const [urls, setUrls] = useState({ paper: '', src1: '', src2: '' })
  const [length, setLength] = useState('60')
  const [audience, setAudience] = useState('conference')
  const [touched, setTouched] = useState(false)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [leaving, setLeaving] = useState(false)

  const fieldError = (f) => {
    const v = urls[f.key].trim()
    if (!v) return f.required ? 'Needed' : null
    return isUrl(v) ? null : 'Not a URL'
  }
  const valid = FIELDS.every((f) => !fieldError(f))

  async function submit(e) {
    e.preventDefault()
    setTouched(true)
    if (!valid) return
    setBusy(true)
    setError(null)
    try {
      const { job_id } = await createJob({
        urls: FIELDS.map((f) => urls[f.key].trim()).filter(Boolean),
        length_sec: Number(length),
        audience,
      })
      // Let the star border sparkle away before the results page takes over.
      const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches
      setLeaving(true)
      setTimeout(() => navigate(`/jobs/${job_id}`), reduce ? 150 : 800)
    } catch (err) {
      setError(`Couldn't start the job: ${err.message}`)
      setBusy(false)
    }
  }

  return (
    <Shell>
      <StarBorder leaving={leaving} />
      <div className="grid items-start gap-12 pt-6 lg:grid-cols-[1.1fr_1fr] lg:pt-16">
        <section className="pop-in">
          <p className="label">Verified talk workshop for researchers</p>
          <h1 className="mt-4 font-sketch text-5xl leading-[1.05] font-normal sm:text-6xl">
            A paper talk where every claim is{' '}
            <span className="scribble"><SlotWord words={HERO_WORDS} className="text-wine" /></span>.
          </h1>
          <p className="mt-6 max-w-md text-lg leading-relaxed text-roast">
            Paste your paper and a source or two. Our agents check the paper’s claims, write a
            talk where every sentence is verified against the paper, then add slides and the
            questions your audience will ask.
          </p>
          <ol className="mt-10 grid max-w-md gap-1 font-ui text-lg text-roast">
            {['Paper check: test its key claims against your sources', 'Verified talk: a script checked line by line, with audio', 'Slides & Q&A: a deck and five hard questions'].map((s, i) => (
              <li key={s} className="grid gap-1">
                <span className="flex gap-3">
                  <span className="text-mocha">0{i + 1}</span>
                  {s}
                </span>
                {i < 2 && (
                  // Doodled arrow down to the next step.
                  <svg aria-hidden viewBox="0 0 24 28" className="ml-1 h-6 w-5 text-gold" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M11 2c-3 6 4 9 1 15s-1 7 0 9" />
                    <path d="M7 21c2 2 4 4 5 5 1-2 3-4 5-6" />
                  </svg>
                )}
              </li>
            ))}
          </ol>
        </section>

        <form onSubmit={submit} noValidate className="card pop-in pb-9">
          <div className="flex items-baseline justify-between border-b border-dashed border-crema px-7 py-5">
            <h2 className="font-hand text-4xl leading-none font-semibold">Your gift</h2>
            <span className="label">gift tag</span>
          </div>

          <div className="grid gap-5 px-7 pt-6">
            {FIELDS.map((f) => {
              const err = touched && fieldError(f)
              return (
                <label key={f.key} className="grid gap-1.5">
                  <span className="flex justify-between font-ui text-[1.05rem]">
                    {f.label}
                    {err && <span className="font-mono text-xs text-v-contradicted">{err}</span>}
                  </span>
                  <input
                    type="url"
                    inputMode="url"
                    value={urls[f.key]}
                    onChange={(e) => setUrls({ ...urls, [f.key]: e.target.value })}
                    placeholder={f.placeholder}
                    aria-invalid={!!err}
                    className={`well w-full px-3.5 py-2.5 font-mono text-sm placeholder:text-mocha/60 focus:bg-paper ${
                      err ? 'ring-1 ring-v-contradicted' : ''
                    }`}
                  />
                </label>
              )
            })}

            <div className="grid gap-4 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <span className="font-ui text-[1.05rem]">Box size (Pitch length)</span>
                <Segmented
                  name="length"
                  value={length}
                  onChange={setLength}
                  options={[
                    { value: '60', label: 'Small box', sub: '1 min' },
                    { value: '180', label: 'Large box', sub: '3 min' },
                  ]}
                />
              </div>
              <div className="grid gap-1.5">
                <span className="font-ui text-[1.05rem]">For</span>
                <Segmented
                  name="audience"
                  value={audience}
                  onChange={setAudience}
                  options={[
                    { value: 'conference', label: 'Conference' },
                    { value: 'committee', label: 'Committee' },
                  ]}
                />
              </div>
            </div>

            {error && <p className="text-sm text-v-contradicted">{error}</p>}

            <button
              type="submit"
              disabled={busy}
              className="pen-btn mt-2 rounded-full bg-wine px-6 py-3.5 font-ui text-xl text-paper shadow-[0_1px_0_rgb(255_255_255/.25)_inset] transition hover:bg-[#65242f] active:translate-y-px disabled:opacity-60"
            >
              {busy ? 'Wrapping…' : 'Wrap it'}
            </button>
          </div>
        </form>
      </div>
    </Shell>
  )
}
