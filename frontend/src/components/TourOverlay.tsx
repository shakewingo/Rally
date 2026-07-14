import { useEffect, useLayoutEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import { useLang } from '../LangContext'
import { useTranslate } from '../useTranslate'
import { getTourSteps } from '../tourSteps'

type Rect = { top: number; left: number; width: number; height: number }

// Guided product tour. Highlights each step's target element and shows a tooltip
// card with progress + navigation. Closing or finishing calls onClose.
export default function TourOverlay({ onClose }: { onClose: () => void }) {
  const { lang } = useLang()
  const t = useTranslate()
  const steps = getTourSteps(lang)
  const [i, setI] = useState(0)
  const [rect, setRect] = useState<Rect | null>(null)

  const step = steps[i]

  function finish() {
    try { localStorage.setItem('rally-tour-done', '1') } catch { /* ignore */ }
    onClose()
  }

  // Measure the target after each step change (and on resize/scroll).
  useLayoutEffect(() => {
    function measure() {
      if (!step.target) { setRect(null); return }
      const el = document.querySelector(step.target)
      if (!el) { setRect(null); return }
      const r = el.getBoundingClientRect()
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height })
      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
    measure()
    window.addEventListener('resize', measure)
    window.addEventListener('scroll', measure, true)
    return () => {
      window.removeEventListener('resize', measure)
      window.removeEventListener('scroll', measure, true)
    }
  }, [i, step.target])

  // Esc closes; arrow keys navigate.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') finish()
      if (e.key === 'ArrowRight' && i < steps.length - 1) setI(i + 1)
      if (e.key === 'ArrowLeft' && i > 0) setI(i - 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  // Tooltip position: centered when unanchored, else below (or above) the target.
  const pad = 8
  const tooltipStyle: CSSProperties = rect
    ? {
        position: 'fixed',
        top: step.placement === 'top' ? undefined : rect.top + rect.height + pad,
        bottom: step.placement === 'top' ? window.innerHeight - rect.top + pad : undefined,
        left: Math.max(12, Math.min(rect.left, window.innerWidth - 360)),
        width: 340,
      }
    : { position: 'fixed', top: '50%', left: '50%', transform: 'translate(-50%, -50%)', width: 360 }

  return (
    <div
      className="tour-backdrop"
      style={{ background: rect ? 'transparent' : 'rgba(20, 16, 10, 0.45)' }}
      onClick={finish}
    >
      {rect && (
        <div
          className="tour-highlight"
          style={{ top: rect.top - 4, left: rect.left - 4, width: rect.width + 8, height: rect.height + 8 }}
        />
      )}
      <div className="tour-card card p-5" style={tooltipStyle} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between">
          <span className="eyebrow">{i + 1} / {steps.length}</span>
          <button onClick={finish} aria-label="Close tour" className="chip" style={{ color: 'var(--faint)', fontSize: 14 }}>✕</button>
        </div>
        <h2 className="heading mt-1">{step.title}</h2>
        <div className="body mt-2">{step.content}</div>
        <div className="flex items-center justify-between mt-4">
          <button
            onClick={() => setI(i - 1)}
            disabled={i === 0}
            className="chip disabled:opacity-30"
            style={{ color: 'var(--muted)', fontWeight: 600 }}
          >
            ← {t('Back')}
          </button>
          {i < steps.length - 1 ? (
            <button
              onClick={() => setI(i + 1)}
              className="rounded-lg px-4 py-2 text-[13px] font-semibold text-white"
              style={{ background: 'var(--ink)' }}
            >
              {t('Next')} →
            </button>
          ) : (
            <button
              onClick={finish}
              className="rounded-lg px-4 py-2 text-[13px] font-semibold text-white"
              style={{ background: 'var(--green)' }}
            >
              {t('Done')}
            </button>
          )}
        </div>
      </div>
    </div>
  )
}