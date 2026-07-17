import { useTranslate } from '../useTranslate'

// Bottom-right feedback link. Hidden unless VITE_FEEDBACK_URL is set at build time.
export default function FloatingFeedback() {
  const t = useTranslate()
  const url = import.meta.env.VITE_FEEDBACK_URL as string | undefined
  if (!url) return null
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      className="floating-btn chip"
      style={{ bottom: 'calc(1.5rem + env(safe-area-inset-bottom))', right: '1.5rem', background: 'var(--card)', border: '1px solid var(--line)', color: 'var(--ink)' }}
    >
      💬 {t('Feedback')}
    </a>
  )
}