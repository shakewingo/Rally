import { useState } from 'react'
import type { Pattern } from '../types'
import { TAG_STYLE, conceptLabel, dimLabel } from '../types'

function PatternCard({ p }: { p: Pattern }) {
  const tag = TAG_STYLE[p.tag] ?? TAG_STYLE.new
  const pct = Math.round(p.severity * 100)
  const faded = p.status === 'faded'
  return (
    <div className="rounded-xl p-4" style={{ border: '1px solid var(--line)', opacity: faded ? 0.6 : 1 }}>
      <div className="flex items-start justify-between gap-3">
        <p className="text-[13.5px] leading-snug font-medium">{p.statement}</p>
        <span
          className="mono shrink-0"
          style={{ fontSize: 11, fontWeight: 600, color: tag.ink, background: tag.bg, padding: '3px 8px', borderRadius: 6 }}
        >
          {tag.label}
        </span>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <div className="flex-1 h-1.5 rounded-full overflow-hidden" style={{ background: '#efe8dc' }}>
          <div className="h-full rounded-full grow-bar" style={{ width: `${pct}%`, background: tag.ink }} />
        </div>
        <div className="mono text-[11px] tabular-nums" style={{ color: 'var(--faint)' }}>{pct}%</div>
      </div>
      <div className="mt-2 mono text-[11px]" style={{ color: 'var(--faint)' }}>
        {dimLabel(p.dimension)} · seen {p.seen}×
        {p.concept && <> · {conceptLabel(p.concept)}</>}
      </div>
    </div>
  )
}

function Group({ label, patterns }: { label: string; patterns: Pattern[] }) {
  if (patterns.length === 0) return null
  return (
    <div className="space-y-3">
      <div className="eyebrow">{label} · {patterns.length}</div>
      {patterns.map((p) => (
        <PatternCard key={p.id} p={p} />
      ))}
    </div>
  )
}

export default function ScoutReport({ patterns }: { patterns: Pattern[] }) {
  const [activeOnly, setActiveOnly] = useState(false)
  // 'resolving' is a live concern (improving, not yet confirmed fixed) — show it in
  // the Active group; its 'resolving' badge sets it apart.
  const active = patterns.filter((p) => p.status === 'active' || p.status === 'resolving')
  const resolved = patterns.filter((p) => p.status === 'resolved')
  const faded = patterns.filter((p) => p.status === 'faded')
  const meta = `active: ${active.length} · faded: ${faded.length} · resolved: ${resolved.length}`

  return (
    <div className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '240ms' }}>
      <div className="flex items-start justify-between gap-3 shrink-0">
        <div>
          <div className="hop">pattern → concept</div>
          <h2 className="text-[15px] font-bold mt-1">Consolidation</h2>
          <p className="text-xs mt-0.5" style={{ color: 'var(--muted)' }}>the weaknesses Rally tracks, grouped into concepts</p>
          {patterns.length > 0 && <div className="eyebrow mt-2">{meta}</div>}
        </div>
        {patterns.length > 0 && (
          <button
            onClick={() => setActiveOnly((v) => !v)}
            className="mono text-[10px] shrink-0 rounded-md px-2 py-1"
            style={{ border: '1px solid var(--line)', color: 'var(--muted)' }}
          >
            {activeOnly ? 'See all' : 'See active only'}
          </button>
        )}
      </div>

      <div className="mt-5 space-y-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {patterns.length === 0 ? (
          <p className="text-[13px]" style={{ color: 'var(--faint)' }}>
            No patterns yet — Rally builds these as you log a few sessions.
          </p>
        ) : (
          <>
            <Group label="Active" patterns={active} />
            {activeOnly && active.length === 0 && (
              <p className="text-[13px]" style={{ color: 'var(--faint)' }}>No active patterns right now.</p>
            )}
            {!activeOnly && <Group label="Resolved" patterns={resolved} />}
            {!activeOnly && <Group label="Faded" patterns={faded} />}
          </>
        )}
      </div>
    </div>
  )
}
