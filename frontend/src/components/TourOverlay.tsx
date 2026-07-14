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

  // On each step: scroll the target into view, then place the highlight ONCE the
  // scroll has settled. Measuring on every scroll event during the smooth scroll
  // makes the box chase the moving target (the "jump then settle" glitch); instead
  // we poll the target's position with rAF until it stops moving, set the rect a
  // single time, and only then attach resize/scroll listeners for later adjustments.
  useLayoutEffect(() => {
    if (!step.target) { setRect(null); return }
    const el = document.querySelector(step.target)
    if (!el) { setRect(null); return }

    let cancelled = false
    const place = () => {
      if (cancelled) return
      const r = el.getBoundingClientRect()
      setRect({ top: r.top, left: r.left, width: r.width, height: r.height })
    }

    el.scrollIntoView({ behavior: 'smooth', block: 'center' })

    let raf = 0
    let lastTop = Number.NaN
    let stableFrames = 0
    const settle = () => {
      if (cancelled) return
      const top = el.getBoundingClientRect().top
      stableFrames = Math.abs(top - lastTop) < 0.5 ? stableFrames + 1 : 0
      lastTop = top
      if (stableFrames >= 3) {           // position held steady ~3 frames → scroll done
        place()                          // set the rect once; CSS eases the box into place
        window.addEventListener('resize', place)
        window.addEventListener('scroll', place, true)
        return
      }
      raf = requestAnimationFrame(settle)
    }
    raf = requestAnimationFrame(settle)

    return () => {
      cancelled = true
      cancelAnimationFrame(raf)
      window.removeEventListener('resize', place)
      window.removeEventListener('scroll', place, true)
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

  // Tooltip position: centered when unanchored, else anchored near the target but
  // always clamped into the viewport on BOTH axes — a target taller than the screen
  // (e.g. a long journal) must never push the card off-screen and trap the user.
  const pad = 8
  const CARD_W = 340
  const CARD_H = 300 // conservative height estimate for vertical clamping
  const tooltipStyle: CSSProperties = rect
    ? {
        position: 'fixed',
        // Prefer just below the target; if that runs off the bottom, sit just above it;
        // finally clamp so the card is always fully visible.
        top: Math.max(
          12,
          Math.min(
            rect.top + rect.height + pad <= window.innerHeight - CARD_H
              ? rect.top + rect.height + pad
              : Math.max(rect.top - CARD_H - pad, 12),
            window.innerHeight - CARD_H - 12,
          ),
        ),
        left: Math.max(12, Math.min(rect.left, window.innerWidth - CARD_W - 12)),
        width: CARD_W,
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