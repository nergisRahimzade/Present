import { useEffect, useLayoutEffect, useRef, useState } from 'react'

const SEEN = 'present-intro-seen'
const DOCK_MS = 700

function shouldPlay() {
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return false
  if (new URLSearchParams(location.search).has('intro')) return true // ?intro forces a replay
  try {
    return !sessionStorage.getItem(SEEN)
  } catch {
    return true
  }
}

/**
 * Full-screen opening animation, once per browser session. Skippable.
 * When it ends, the snow globe flies into the header's gift logo and the
 * wordmark lands on the header's "Present", while the page's cards pop in.
 */
export function Intro() {
  const [phase, setPhase] = useState(() => (shouldPlay() ? 'playing' : 'gone'))
  const [mark, setMark] = useState(false)
  const canvas = useRef(null)
  const fx = useRef(null)
  const stage = useRef(null)
  const word = useRef(null)
  const scene = useRef(null)

  useLayoutEffect(() => {
    document.documentElement.classList.toggle('intro-playing', phase === 'playing')
  }, [phase])

  useEffect(() => {
    if (phase !== 'playing') return
    let cancelled = false
    const finish = () => setPhase((p) => (p === 'playing' ? 'leaving' : p))
    // three.js is loaded only when the intro actually plays.
    import('./sketchIntro').then(({ mountIntro }) => {
      if (cancelled) return
      scene.current = mountIntro({ canvas: canvas.current, fx: fx.current, onMark: () => setMark(true), onDone: finish })
    }, finish)
    const skip = (e) => e.key !== 'Tab' && finish()
    addEventListener('keydown', skip)
    // Safety net: never block the page for more than 5 s, whatever the scene does.
    const safety = setTimeout(finish, 5000)
    return () => {
      cancelled = true
      clearTimeout(safety)
      removeEventListener('keydown', skip)
    }
  }, [phase])

  // Hand-off: fly the globe into the logo and the wordmark onto the header.
  useLayoutEffect(() => {
    if (phase !== 'leaving') return
    const ease = 'cubic-bezier(.65,0,.25,1)'
    const logo = document.querySelector('[data-intro-logo]')?.getBoundingClientRect()
    const globe = scene.current?.globeOnScreen?.()
    if (logo && globe && stage.current) {
      const s = logo.height / globe.h
      const dx = logo.left + logo.width / 2 - globe.x
      const dy = logo.top + logo.height / 2 - globe.y
      stage.current.style.transformOrigin = `${globe.x}px ${globe.y}px`
      stage.current.animate(
        [{ transform: 'none', opacity: 1 }, { transform: `translate(${dx}px,${dy}px) scale(${s})`, opacity: 0.85, offset: 0.85 }, { transform: `translate(${dx}px,${dy}px) scale(${s})`, opacity: 0 }],
        { duration: DOCK_MS, easing: ease, fill: 'forwards' },
      )
    } else {
      stage.current?.animate([{ opacity: 1 }, { opacity: 0 }], { duration: DOCK_MS, fill: 'forwards' })
    }
    const target = document.querySelector('[data-intro-word]')?.getBoundingClientRect()
    const from = word.current?.getBoundingClientRect()
    if (mark && target && from) {
      const s = target.height / from.height
      word.current.style.transformOrigin = '0 0'
      word.current.animate(
        [{ transform: 'none' }, { transform: `translate(${target.left - from.left}px,${target.top - from.top}px) scale(${s})`, opacity: 1, offset: 0.9 }, { transform: `translate(${target.left - from.left}px,${target.top - from.top}px) scale(${s})`, opacity: 0 }],
        { duration: DOCK_MS, easing: ease, fill: 'forwards' },
      )
    }
    try {
      sessionStorage.setItem(SEEN, '1')
    } catch {
      /* private mode: the intro just plays again next time */
    }
    const t = setTimeout(() => {
      scene.current?.()
      setPhase('gone')
    }, DOCK_MS + 50)
    return () => clearTimeout(t)
  }, [phase, mark])

  if (phase === 'gone') return null
  const leaving = phase === 'leaving'
  return (
    <div className={`intro fixed inset-0 z-50 ${leaving ? 'pointer-events-none' : ''}`} aria-hidden="true">
      <div className={`absolute inset-0 bg-oat transition-opacity duration-[600ms] ${leaving ? 'opacity-0' : ''}`} />
      <div ref={stage} className="absolute inset-0">
        <canvas ref={canvas} className="absolute inset-0 size-full touch-none" />
        <canvas ref={fx} className="pointer-events-none absolute inset-0 size-full" />
      </div>
      <div className={`intro-mark pointer-events-none absolute inset-x-0 bottom-[6vh] text-center ${mark ? 'on' : 'invisible'}`}>
        <p ref={word} className="inline-block font-hand text-7xl leading-none font-semibold sm:text-8xl">Present</p>
        <p className={`mt-2 text-roast transition-opacity duration-300 ${leaving ? 'opacity-0' : ''}`}>
          A pitch where every claim comes <i className="font-display text-lg text-wine">with a receipt.</i>
        </p>
      </div>
      {!leaving && (
        <button
          type="button"
          onClick={() => setPhase('leaving')}
          className="absolute top-5 right-5 rounded-full border border-espresso/20 px-4 py-2 text-sm text-roast hover:text-espresso"
        >
          Skip intro
        </button>
      )}
    </div>
  )
}
