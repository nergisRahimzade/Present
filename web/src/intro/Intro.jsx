import { useEffect, useRef, useState } from 'react'

const SEEN = 'present-intro-seen'

function shouldPlay() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return false
  if (new URLSearchParams(location.search).has('intro')) return true // ?intro forces a replay
  try {
    return !sessionStorage.getItem(SEEN)
  } catch {
    return true
  }
}

/** Full-screen opening animation, once per browser session. Skippable. */
export function Intro() {
  const [phase, setPhase] = useState(() => (shouldPlay() ? 'playing' : 'gone'))
  const [mark, setMark] = useState(false)
  const canvas = useRef(null)
  const fx = useRef(null)

  useEffect(() => {
    if (phase !== 'playing') return
    let cleanup = () => {}
    let cancelled = false
    const finish = () => setPhase((p) => (p === 'playing' ? 'leaving' : p))
    // three.js is loaded only when the intro actually plays.
    import('./sketchIntro').then(({ mountIntro }) => {
      if (cancelled) return
      cleanup = mountIntro({ canvas: canvas.current, fx: fx.current, onMark: () => setMark(true), onDone: finish })
    }, finish)
    const skip = (e) => e.key !== 'Tab' && finish()
    addEventListener('keydown', skip)
    return () => {
      cancelled = true
      removeEventListener('keydown', skip)
      cleanup()
    }
  }, [phase])

  useEffect(() => {
    if (phase !== 'leaving') return
    try {
      sessionStorage.setItem(SEEN, '1')
    } catch {
      /* private mode: the intro just plays again next time */
    }
    const t = setTimeout(() => setPhase('gone'), 650)
    return () => clearTimeout(t)
  }, [phase])

  if (phase === 'gone') return null
  return (
    <div
      className={`intro fixed inset-0 z-50 bg-oat transition-opacity duration-[650ms] ${phase === 'leaving' ? 'pointer-events-none opacity-0' : ''}`}
      aria-hidden="true"
    >
      <canvas ref={canvas} className="absolute inset-0 size-full touch-none" />
      <canvas ref={fx} className="pointer-events-none absolute inset-0 size-full" />
      <div className={`intro-mark pointer-events-none absolute inset-x-0 bottom-[6vh] text-center ${mark ? 'on' : 'invisible'}`}>
        <p className="font-display text-6xl tracking-tight sm:text-7xl">Present</p>
        <p className="mt-2 text-roast">
          A pitch where every claim comes <i className="font-display text-lg text-wine">with a receipt.</i>
        </p>
      </div>
      <button
        type="button"
        onClick={() => setPhase('leaving')}
        className="absolute top-5 right-5 rounded-full border border-espresso/20 px-4 py-2 text-sm text-roast hover:text-espresso"
      >
        Skip intro
      </button>
    </div>
  )
}
