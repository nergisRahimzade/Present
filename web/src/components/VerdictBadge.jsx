import { VERDICTS } from '../lib/verdicts'

export function VerdictBadge({ verdict, onClick, active = false, withLabel = false }) {
  const v = VERDICTS[verdict]
  if (!v) return null
  const Tag = onClick ? 'button' : 'span'
  return (
    <Tag
      type={onClick ? 'button' : undefined}
      onClick={onClick}
      title={`${v.label}: ${v.hint}`}
      className={`inline-flex h-6 items-center gap-1 rounded-full px-2 align-middle font-mono text-xs font-medium transition ${
        onClick ? 'cursor-pointer hover:-translate-y-px' : ''
      } ${active ? 'ring-2 ring-offset-1 ring-offset-paper' : ''}`}
      style={{
        color: v.color,
        background: `color-mix(in oklab, ${v.color} 14%, transparent)`,
        '--tw-ring-color': v.color,
      }}
    >
      <span aria-hidden>{v.mark}</span>
      {withLabel ? v.label : <span className="sr-only">{v.label}</span>}
    </Tag>
  )
}
