import { useState } from 'react'
import { useTranslate } from '../useTranslate'

// Full-screen invite-code entry. Shown when a protected endpoint returns 403.
export default function InviteGate({ onUnlock }: { onUnlock: () => void }) {
  const t = useTranslate()
  const [code, setCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  async function submit() {
    setBusy(true)
    setError(null)
    try {
      const r = await fetch('/api/invite/validate', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ code: code.trim() }),
      })
      if (r.ok) {
        onUnlock()
      } else {
        setError(t('That code is not valid or has been used up.'))
      }
    } catch {
      setError(t('Something went wrong. Please try again.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="invite-gate">
      <div className="card p-8 w-full max-w-sm">
        <h1 className="display">Rally</h1>
        <p className="caption mt-2">{t('Rally is in private beta. Enter your invite code to continue.')}</p>
        <input
          value={code}
          onChange={(e) => setCode(e.target.value)}
          onKeyDown={(e) => { if (e.key === 'Enter' && code.trim()) submit() }}
          placeholder="RALLY-BETA-XXXXXXXX"
          className="body w-full rounded-lg px-3 py-2 mt-4"
          style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
        />
        <button
          onClick={submit}
          disabled={!code.trim() || busy}
          className="mt-3 w-full rounded-lg px-4 py-2.5 text-[13px] font-semibold text-white disabled:opacity-40"
          style={{ background: 'var(--ink)' }}
        >
          {busy ? t('Checking…') : t('Enter')}
        </button>
        {error && <p className="chip mt-3" style={{ color: 'var(--clay)', fontWeight: 500 }}>{error}</p>}
      </div>
    </div>
  )
}
