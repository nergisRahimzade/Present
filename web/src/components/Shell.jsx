import { Link } from 'react-router-dom'
import { USE_MOCK } from '../lib/api'

export function Shell({ children, right }) {
  return (
    <div className="mx-auto flex min-h-dvh max-w-6xl flex-col px-5 sm:px-8">
      <header className="flex items-center justify-between py-6">
        <Link to="/" className="group flex items-center gap-2.5">
          <img src="/gift.svg" alt="" data-intro-logo className="size-8 transition-transform group-hover:-rotate-6" />
          <span data-intro-word className="font-sketch text-3xl leading-none font-normal">Present</span>
        </Link>
        {right}
      </header>
      {USE_MOCK && (
        <p role="note" className="rounded-xl border border-gold/50 bg-gold/10 px-4 py-2 text-sm text-roast">
          <span className="font-medium text-espresso">Demo mode</span> — showing a sample result. Your links aren’t processed yet.
        </p>
      )}
      <main className="flex-1 pb-16">{children}</main>
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-crema py-5 text-xs text-mocha">
        <span>Built at AgentVerse Winterhack, AWS Builder Loft, San Francisco</span>
        <span className="font-mono">every claim, with a receipt</span>
      </footer>
    </div>
  )
}

/** Shown for unknown pages and unknown jobs. */
export function NotFound({ title = 'Page not found', detail }) {
  return (
    <Shell>
      <div className="card mt-10 p-8">
        <h1 className="font-hand text-4xl font-semibold">{title}</h1>
        {detail && <p className="mt-2 text-roast">{detail}</p>}
        <Link to="/" className="mt-4 inline-block text-sage underline">Go to the home page</Link>
      </div>
    </Shell>
  )
}
