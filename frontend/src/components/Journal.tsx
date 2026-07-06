import type { Consolidation, Observation, Session } from '../types'
import { dimLabel } from '../types'

const DIFF_TAGS: { key: keyof Consolidation; label: string; ink: string; bg: string }[] = [
  { key: 'new', label: 'new', ink: '#3a5fc4', bg: '#eaeff8' },
  { key: 'reinforced', label: 'strengthened', ink: '#3f8a5e', bg: '#edf4ee' },
  { key: 'decayed', label: 'fading', ink: '#9a8757', bg: '#f4efe2' },
  { key: 'faded', label: 'faded', ink: '#a8a29e', bg: '#f0ece4' },
  { key: 'resolved', label: 'resolved', ink: '#3f8a5e', bg: '#e6f1ea' },
]

function DiffTags({ c }: { c: Consolidation }) {
  const shown = DIFF_TAGS.filter((t) => c[t.key] > 0)
  if (shown.length === 0) {
    return <span className="mono text-[10.5px]" style={{ color: 'var(--faint)' }}>no memory change</span>
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {shown.map((t) => (
        <span
          key={t.key}
          className="mono"
          style={{ fontSize: 10.5, fontWeight: 600, color: t.ink, background: t.bg, padding: '2px 7px', borderRadius: 5 }}
        >
          {c[t.key]} {t.label}
        </span>
      ))}
    </div>
  )
}

function ObservationLine({ o }: { o: Observation }) {
  const clauses = [
    o.situation && `situation: ${o.situation}`,
    o.outcome && `outcome: ${o.outcome}`,
    o.error_pattern && `error: ${o.error_pattern}`,
  ].filter(Boolean)
  return (
    <li className="text-[12px] leading-snug" style={{ color: '#5c554b' }}>
      {o.source_ref && (
        <span className="mono" style={{ color: 'var(--faint)', marginRight: 6 }}>
          {o.source_ref}
        </span>
      )}
      <span className="font-medium">{dimLabel(o.stroke)}</span>
      {clauses.length > 0 && <span> — {clauses.join('; ')}</span>}
    </li>
  )
}

function Observations({ items }: { items: Observation[] }) {
  if (items.length === 0) return null
  return (
    <div className="mt-2">
      <p className="eyebrow mb-1">what Rally noticed</p>
      <ul className="space-y-1">
        {items.map((o) => (
          <ObservationLine key={o.id} o={o} />
        ))}
      </ul>
    </div>
  )
}

function JournalEntry({ s }: { s: Session }) {
  return (
    <li className="relative pl-5">
      <span
        className="absolute left-0 top-[6px] w-[7px] h-[7px] rounded-full"
        style={{ background: 'var(--green)', boxShadow: '0 0 0 3px var(--card)' }}
      />
      <div className="flex items-center justify-between gap-2">
        <time className="mono text-[11px]" style={{ color: 'var(--faint)' }}>
          {s.played_at ?? s.created_at.slice(0, 10)}
        </time>
        {s.status === 'failed' && (
          <span
            className="mono"
            style={{ fontSize: 10, color: '#9a8757', background: '#f4efe2', padding: '2px 7px', borderRadius: 5 }}
          >
            saved · analysis pending
          </span>
        )}
      </div>
      {s.source === 'video' && s.media_ref ? (
        <video
          controls
          preload="metadata"
          src={s.media_ref}
          className="mt-1.5 rounded-lg"
          style={{ width: 200, height: 112, objectFit: 'cover', background: '#000' }}
        />
      ) : (
        <p className="text-[13px] leading-relaxed mt-1 whitespace-pre-wrap" style={{ color: '#5c554b' }}>
          {s.raw_note}
        </p>
      )}
      {s.source === 'video' && <Observations items={s.observations} />}
      <div className="mt-2">{s.consolidation && <DiffTags c={s.consolidation} />}</div>
    </li>
  )
}

export default function Journal({ sessions }: { sessions: Session[] }) {
  return (
    <div className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '320ms' }}>
      <div className="flex items-baseline justify-between gap-3 shrink-0">
        <div>
          <h2 className="text-[15px] font-bold">Journal</h2>
          <p className="text-xs mt-0.5" style={{ color: 'var(--muted)' }}>how your logs get evolved</p>
        </div>
        {sessions.length > 0 && (
          <div className="eyebrow shrink-0">
            {sessions.length} {sessions.length === 1 ? 'entry' : 'entries'}
          </div>
        )}
      </div>

      <div className="mt-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {sessions.length === 0 ? (
          <p className="text-[13px]" style={{ color: 'var(--faint)' }}>
            No sessions yet — log your first one to start the record.
          </p>
        ) : (
          <ul className="space-y-5" style={{ borderLeft: '1px solid var(--line)', marginLeft: '3px' }}>
            {sessions.map((s) => (
              <JournalEntry key={s.id} s={s} />
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
