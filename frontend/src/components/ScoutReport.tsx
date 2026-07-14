import { useState } from 'react'
import type { Pattern } from '../types'
import { TAG_STYLE, conceptLabel, dimLabel, tagLabel } from '../types'
import { useTranslate } from '../useTranslate'
import { useLang } from '../LangContext'

function PatternCard({ p }: { p: Pattern }) {
  const t = useTranslate()
  const { lang } = useLang()
  const tag = TAG_STYLE[p.tag] ?? TAG_STYLE.new
  const pct = Math.round(p.severity * 100)
  const faded = p.status === 'faded'
  const isRelapsed = p.tag === 'relapsed'

  return (
    <div
      className="rounded-xl p-4"
      style={{
        border: '1px solid var(--line)',
        borderLeft: isRelapsed ? '3px solid var(--clay)' : '1px solid var(--line)',
        opacity: faded ? 0.6 : 1,
      }}
    >
      <div className="flex items-start justify-between gap-3">
        <p className="body font-medium leading-snug">{t(p.statement)}</p>
        <span
          className="chip shrink-0"
          style={{ color: tag.ink, background: tag.bg, padding: '3px 8px', borderRadius: 6 }}
        >
          {tagLabel(p.tag, lang)}
        </span>
      </div>
      <div className="mt-3 flex items-center gap-3">
        <div className="flex-1 h-1.5 rounded-full overflow-hidden" style={{ background: '#efe8dc' }}>
          <div className="h-full rounded-full grow-bar" style={{ width: `${pct}%`, background: tag.ink }} />
        </div>
        <div className="chip tabular-nums" style={{ color: 'var(--faint)', fontWeight: 500 }}>{pct}%</div>
      </div>
      <div className="mt-2 chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
        {dimLabel(p.dimension, lang)} · {t('seen')} {p.seen}×
        {p.concept && <> · {t(conceptLabel(p.concept))}</>}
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
  const t = useTranslate()
  const [activeOnly, setActiveOnly] = useState(false)
  const active = patterns.filter((p) => p.status === 'active' || p.status === 'resolving')
  const resolved = patterns.filter((p) => p.status === 'resolved')
  const faded = patterns.filter((p) => p.status === 'faded')
  const meta = `${active.length} ${t('active')} · ${resolved.length} ${t('resolved')} · ${faded.length} ${t('faded')}`

  return (
    <div data-tour="scout-report" className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '240ms' }}>
      <div className="flex items-start justify-between gap-3 shrink-0">
        <div>
          <h2 className="heading">{t('Scouting Report')}</h2>
          <p className="caption mt-0.5">{t('what Rally knows about your game')}</p>
          {patterns.length > 0 && <div className="eyebrow mt-2">{meta}</div>}
        </div>
        {patterns.length > 0 && (
          <button
            onClick={() => setActiveOnly((v) => !v)}
            className="chip shrink-0 rounded-md px-2 py-1"
            style={{ border: '1px solid var(--line)', color: 'var(--muted)', fontWeight: 500 }}
          >
            {activeOnly ? t('See all') : t('See active only')}
          </button>
        )}
      </div>

      <div className="mt-5 space-y-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {patterns.length === 0 ? (
          <p className="caption">
            {t('Log a few sessions and Rally will start spotting patterns in your game.')}
          </p>
        ) : (
          <>
            <Group label={t('Active')} patterns={active} />
            {activeOnly && active.length === 0 && (
              <p className="caption">{t('No active patterns right now.')}</p>
            )}
            {!activeOnly && <Group label={t('Resolved')} patterns={resolved} />}
            {!activeOnly && <Group label={t('Faded')} patterns={faded} />}
          </>
        )}
      </div>
    </div>
  )
}