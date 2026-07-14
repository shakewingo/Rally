import type { Consolidation, Observation, Session } from '../types'
import { DIFF_ORDER, TAG_STYLE, dimLabel, tagLabel } from '../types'
import { useTranslate } from '../useTranslate'
import { useLang } from '../LangContext'

function DiffTags({ c }: { c: Consolidation }) {
  const t = useTranslate()
  const { lang } = useLang()
  const shown = DIFF_ORDER.filter((k) => c[k] > 0)
  if (shown.length === 0) {
    return <span className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>{t('no memory change')}</span>
  }
  return (
    <div className="flex flex-wrap gap-1.5">
      {shown.map((k) => {
        const style = TAG_STYLE[k]
        return (
          <span
            key={k}
            className="chip"
            style={{ color: style.ink, background: style.bg, padding: '2px 7px', borderRadius: 5 }}
          >
            {c[k]} {tagLabel(k, lang)}
          </span>
        )
      })}
    </div>
  )
}

function ObservationLine({ o }: { o: Observation }) {
  const t = useTranslate()
  const { lang } = useLang()
  return (
    <li>
      <div className="flex items-center gap-2 mb-1.5">
        {o.source_ref && (
          <span className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
            {o.source_ref}
          </span>
        )}
        <span className="caption font-medium" style={{ color: 'var(--ink)' }}>
          {dimLabel(o.stroke, lang)}
        </span>
      </div>
      <div className="ml-1 space-y-1">
        {o.situation && (
          <div className="obs-section" style={{ borderLeftColor: 'var(--blue)' }}>
            <span className="chip" style={{ color: 'var(--blue)', flexShrink: 0 }}>{t('situation')}</span>
            <span className="caption" style={{ color: '#5c554b' }}>{t(o.situation)}</span>
          </div>
        )}
        {o.outcome && (
          <div className="obs-section" style={{ borderLeftColor: 'var(--amber)' }}>
            <span className="chip" style={{ color: 'var(--amber)', flexShrink: 0 }}>{t('outcome')}</span>
            <span className="caption" style={{ color: '#5c554b' }}>{t(o.outcome)}</span>
          </div>
        )}
        {o.error_pattern ? (
          <div className="obs-section" style={{ borderLeftColor: 'var(--clay)' }}>
            <span className="chip" style={{ color: 'var(--clay)', flexShrink: 0 }}>{t('error')}</span>
            <span className="caption" style={{ color: '#5c554b' }}>{t(o.error_pattern)}</span>
          </div>
        ) : (
          <div className="obs-section" style={{ borderLeftColor: 'var(--green)' }}>
            <span className="caption" style={{ color: 'var(--faint)' }}>
              {t('no error pattern detected')}
            </span>
          </div>
        )}
      </div>
    </li>
  )
}

function Observations({ items }: { items: Observation[] }) {
  const t = useTranslate()
  if (items.length === 0) return null
  return (
    <div className="mt-2">
      <p className="eyebrow mb-1">{t('what Rally noticed')}</p>
      <ul className="space-y-3">
        {items.map((o) => (
          <ObservationLine key={o.id} o={o} />
        ))}
      </ul>
    </div>
  )
}

function JournalEntry({ s, onDelete, onRetry, deleting, retrying }: {
  s: Session
  onDelete: (id: number) => void
  onRetry?: (id: number) => void
  deleting: boolean
  retrying: boolean
}) {
  const t = useTranslate()
  return (
    <li className="relative pl-5">
      <span
        className="absolute left-0 top-[6px] w-[7px] h-[7px] rounded-full"
        style={{ background: s.status === 'failed' ? 'var(--amber)' : 'var(--green)', boxShadow: '0 0 0 3px var(--card)' }}
      />
      <div className="flex items-center justify-between gap-2">
        <time className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
          {s.played_at ?? s.created_at.slice(0, 10)}
        </time>
        <div className="flex items-center gap-2">
          {s.status === 'pending' && (
            <span
              className="chip"
              style={{ color: 'var(--blue)', background: '#eaeff8', padding: '2px 7px', borderRadius: 5 }}
            >
              {t('analyzing…')}
            </span>
          )}
          {s.status === 'failed' && (
            <>
              <span
                className="chip"
                style={{ color: '#9a8757', background: '#f4efe2', padding: '2px 7px', borderRadius: 5 }}
                title={s.error ?? undefined}
              >
                {t('saved · analysis pending')}
              </span>
              {onRetry && (
                <button
                  onClick={() => onRetry(s.id)}
                  disabled={retrying}
                  className="chip disabled:opacity-40"
                  style={{
                    color: 'var(--blue)',
                    fontWeight: 500,
                    cursor: 'pointer',
                    border: '1px solid var(--line)',
                    borderRadius: 6,
                    padding: '1px 7px',
                    fontSize: 13,
                    lineHeight: 1.4,
                  }}
                  title={t('Retry analysis')}
                >
                  {t('↻ retry')}
                </button>
              )}
            </>
          )}
          {s.status === 'failed' && s.error && (
            <p className="micro mt-1" style={{ color: 'var(--clay)', maxWidth: 320, lineHeight: 1.5 }}>
              {s.error}
            </p>
          )}
          <button
            onClick={() => onDelete(s.id)}
            disabled={deleting}
            className="chip disabled:opacity-40"
            style={{
              color: 'var(--clay)',
              fontWeight: 500,
              cursor: 'pointer',
              border: '1px solid var(--line)',
              borderRadius: 6,
              padding: '1px 7px',
              fontSize: 13,
              lineHeight: 1.4,
            }}
            title={t('Delete session')}
          >
            {t('×')}
          </button>
        </div>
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
        <p className="body leading-relaxed mt-1 whitespace-pre-wrap" style={{ color: '#5c554b' }}>
          {s.raw_note}
        </p>
      )}
      {s.source === 'video' && <Observations items={s.observations} />}
      <div className="mt-2">{s.consolidation && <DiffTags c={s.consolidation} />}</div>
    </li>
  )
}

export default function Journal({ sessions, onDelete, onRetry, deleting, retrying }: {
  sessions: Session[]
  onDelete: (id: number) => void
  onRetry?: (id: number) => void
  deleting: boolean
  retrying: boolean
}) {
  const t = useTranslate()
  return (
    <div data-tour="journal" className="card p-6 rise flex flex-col lg:h-full lg:min-h-0" style={{ animationDelay: '320ms' }}>
      <div className="flex items-baseline justify-between gap-3 shrink-0">
        <div>
          <h2 className="heading">{t('Journal')}</h2>
          <p className="caption mt-0.5">{t('your notes, and what Rally noticed each time')}</p>
        </div>
        {sessions.length > 0 && (
          <div className="eyebrow shrink-0">
            {sessions.length} {sessions.length === 1 ? t('entry') : t('entries')}
          </div>
        )}
      </div>

      <div className="mt-5 flex-1 lg:min-h-0 overflow-y-auto pr-1 -mr-2">
        {sessions.length === 0 ? (
          <p className="caption">
            {t('No sessions yet — log your first one to start the record.')}
          </p>
        ) : (
          <ul className="space-y-5" style={{ borderLeft: '1px solid var(--line)', marginLeft: '3px' }}>
            {sessions.map((s) => (
              <JournalEntry key={s.id} s={s} onDelete={onDelete} onRetry={onRetry} deleting={deleting} retrying={retrying} />
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}