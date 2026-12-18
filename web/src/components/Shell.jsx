import { Link } from 'react-router-dom'

export function Shell({ children, right }) {
  return (
    <div className="mx-auto flex min-h-dvh max-w-6xl flex-col px-5 sm:px-8">
      <header className="flex items-center justify-between py-6">
        <Link to="/" className="group flex items-center gap-2.5">
          <img src="/gift.svg" alt="" data-intro-logo className="size-8 transition-transform group-hover:-rotate-6" />
          <span data-intro-word className="font-display text-xl font-semibold tracking-tight">Present</span>
        </Link>
        {right}
      </header>
      <main className="flex-1 pb-16">{children}</main>
      <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-crema py-5 text-xs text-mocha">
        <span>Built at AgentVerse Winterhack, AWS Builder Loft, San Francisco</span>
        <span className="font-mono">every claim, with a receipt</span>
      </footer>
    </div>
  )
}
