// A small pen-drawn bow, used beside the score and on the ribbon band.
export function Bow({ className = '' }) {
  return (
    <svg viewBox="0 0 40 24" className={className} aria-hidden>
      <path d="M20 12c-4-8-15-10-14-3 .8 4.6 9.6 4.2 14 3zm0 0c4-8 15-10 14-3-.8 4.6-9.6 4.2-14 3z" fill="var(--color-wine)" stroke="var(--color-espresso)" strokeWidth="1.2" strokeLinejoin="round" />
      <path d="M18.5 12.5 14 22M21.5 12.5 26 22" stroke="var(--color-wine)" strokeWidth="2.6" strokeLinecap="round" />
      <path d="M18.5 12.5 14 22M21.5 12.5 26 22" stroke="var(--color-espresso)" strokeWidth=".9" strokeLinecap="round" fill="none" opacity=".7" />
      <circle cx="20" cy="12" r="2.6" fill="var(--color-gold)" stroke="var(--color-espresso)" strokeWidth="1" />
    </svg>
  )
}
