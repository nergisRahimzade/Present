import { useEffect, useMemo, useState } from 'react'

/**
 * A hand-drawn muted-gold frame around the page, with little stars that twinkle.
 * The line "boils" (three slightly different pen passes shown in turn, like a
 * hand-drawn animation). With leaving=true the stars sparkle away and the line fades.
 */
const INSET = 14
const STAR_GAP = 150

// Seeded random so the drawing doesn't jump on every render.
function rng(seed) {
  let s = seed
  return () => ((s = (s * 16807) % 2147483647) / 2147483647)
}

function sketchRect(w, h, seed) {
  const r = rng(seed)
  const j = () => (r() - 0.5) * 3
  const pts = []
  const edge = (x1, y1, x2, y2) => {
    const n = Math.max(2, Math.round(Math.hypot(x2 - x1, y2 - y1) / 60))
    for (let i = 0; i < n; i++) pts.push([x1 + ((x2 - x1) * i) / n + j(), y1 + ((y2 - y1) * i) / n + j()])
  }
  const a = INSET, b = w - INSET, c = h - INSET
  edge(a, a, b, a); edge(b, a, b, c); edge(b, c, a, c); edge(a, c, a, a)
  pts.push([pts[0][0] + 6, pts[0][1] + j()]) // pen overshoots where it started
  return 'M' + pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L')
}

function starPath(cx, cy, size, seed) {
  const r = rng(seed)
  const pts = []
  for (let i = 0; i < 10; i++) {
    const rad = (i % 2 ? size * 0.42 : size) * (0.9 + r() * 0.2)
    const ang = (Math.PI / 5) * i - Math.PI / 2
    pts.push([cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad])
  }
  return 'M' + pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(' L') + 'Z'
}

function starsAlong(w, h) {
  const a = INSET, b = w - INSET, c = h - INSET
  const per = 2 * (b - a) + 2 * (c - a)
  const n = Math.max(8, Math.floor(per / STAR_GAP))
  const out = []
  for (let i = 0; i < n; i++) {
    let d = (i + 0.5) * (per / n)
    let x, y
    if (d < b - a) [x, y] = [a + d, a]
    else if ((d -= b - a) < c - a) [x, y] = [b, a + d]
    else if ((d -= c - a) < b - a) [x, y] = [b - d, c]
    else [x, y] = [a, c - (d - (b - a))]
    out.push({ x, y, size: i % 3 === 0 ? 7 : 4.5, seed: i + 7, delay: ((i * 0.37) % 2.4).toFixed(2) })
  }
  return out
}

export function StarBorder({ leaving = false }) {
  const [size, setSize] = useState({ w: window.innerWidth, h: window.innerHeight })
  useEffect(() => {
    const on = () => setSize({ w: window.innerWidth, h: window.innerHeight })
    window.addEventListener('resize', on)
    return () => window.removeEventListener('resize', on)
  }, [])
  const { w, h } = size
  const passes = useMemo(() => [1, 2, 3].map((s) => sketchRect(w, h, s * 977)), [w, h])
  const stars = useMemo(() => starsAlong(w, h), [w, h])

  return (
    <svg className={`star-border ${leaving ? 'leaving' : ''}`} width={w} height={h} viewBox={`0 0 ${w} ${h}`} aria-hidden>
      <g className="sb-line">
        {passes.map((d, i) => (
          <path key={i} d={d} className={`sb-pass sb-pass-${i}`} />
        ))}
      </g>
      {stars.map((s, i) => (
        <g key={i} className="sb-star" style={{ '--d': `${s.delay}s`, '--i': i, transformOrigin: `${s.x}px ${s.y}px` }}>
          <path d={starPath(s.x, s.y, s.size, s.seed)} />
        </g>
      ))}
    </svg>
  )
}
