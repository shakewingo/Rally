// Bottom-right '?' button that launches the product tour. Sits above the feedback pill.
export default function FloatingTourButton({ onClick }: { onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      aria-label="Start product tour"
      className="floating-btn"
      style={{ bottom: 'calc(5rem + env(safe-area-inset-bottom))', right: '1.5rem', width: 40, height: 40, justifyContent: 'center', padding: 0, background: 'var(--blue)', color: '#fff', fontWeight: 700, border: 'none' }}
    >
      ?
    </button>
  )
}