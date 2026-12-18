import { useEffect, useRef } from 'react'

// Rolls through `words` like a slot reel, slowing down onto the last one.
// Imperative on purpose: React state per frame would stutter.
export function SlotWord({ words, className = '' }) {
  const ref = useRef(null)

  useEffect(() => {
    const el = ref.current
    const last = words[words.length - 1]
    const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches
    const measure = (word) => {
      const probe = document.createElement('b')
      probe.textContent = word
      probe.style.visibility = 'hidden'
      el.appendChild(probe)
      const w = probe.getBoundingClientRect().width
      probe.remove()
      return w
    }
    const show = (word) => {
      el.replaceChildren(Object.assign(document.createElement('b'), { textContent: word }))
      el.style.width = `calc(${measure(word)}px + 0.18em)`
    }
    if (reduce) {
      show(last)
      return
    }

    let cancelled = false
    const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
    const run = async () => {
      await document.fonts.ready
      show(words[0])
      await sleep(500)
      for (let i = 1; i < words.length; i++) {
        if (cancelled) return
        const dur = 220 + ((i / (words.length - 1)) ** 2) * 380
        const prev = el.lastElementChild
        const next = Object.assign(document.createElement('b'), { textContent: words[i] })
        el.style.width = `calc(${measure(words[i])}px + 0.18em)`
        el.appendChild(next)
        const ease = 'cubic-bezier(.2,.7,.2,1)'
        next.animate([{ transform: 'translateY(115%)' }, { transform: 'none' }], { duration: dur, easing: ease })
        prev?.animate([{ transform: 'none' }, { transform: 'translateY(-115%)' }], { duration: dur, easing: ease, fill: 'forwards' })
        await sleep(dur)
        prev?.remove()
      }
    }
    run()
    return () => {
      cancelled = true
    }
  }, [words])

  return <span ref={ref} className={`slot ${className}`} aria-label={words[words.length - 1]} />
}
