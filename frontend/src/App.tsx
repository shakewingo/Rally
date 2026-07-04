import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'

// Day 1: log a session note -> Rally extracts observations (the "journal" tier).
// Dashboard / scouting report arrive on Days 2-4.

interface Observation {
  id: number
  stroke: string
  situation: string | null
  outcome: string | null
  error_pattern: string | null
  confidence: number
  source_ref: string | null
}

interface Session {
  id: number
  created_at: string
  played_at: string | null
  raw_note: string
  status: 'pending' | 'ingested' | 'failed'
  error: string | null
  observations: Observation[]
}

function formatDiff(d: Record<string, number>): string {
  const parts: string[] = []
  if (d.new) parts.push(`${d.new} new`)
  if (d.reinforced) parts.push(`${d.reinforced} reinforced`)
  if (d.faded) parts.push(`${d.faded} fading`)
  if (d.resolved) parts.push(`✓ ${d.resolved} improved`)
  return parts.length
    ? `Rally updated its notes: ${parts.join(' · ')}`
    : 'Rally updated its notes: no new patterns yet'
}

export default function App() {
  const [sessionsList, setSessionsList] = useState<Session[]>([])
  const [note, setNote] = useState('')
  const [playedAt, setPlayedAt] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(null)

  const refresh = () =>
    fetch('/api/sessions')
      .then((r) => r.json())
      .then(setSessionsList)
      .catch((e) => setError(String(e)))

  useEffect(() => {
    refresh()
  }, [])

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!note.trim() || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      const resp = await fetch('/api/sessions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note, played_at: playedAt || null }),
      })
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      setNote('')
      setPlayedAt('')
      const cons = await fetch('/api/consolidate', { method: 'POST' })
      if (cons.ok) setBanner(formatDiff((await cons.json()).diff))
      await refresh()
    } catch (e) {
      setError(String(e))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <main className="min-h-screen bg-stone-50 text-stone-900 p-6">
      <div className="mx-auto w-full max-w-2xl space-y-8">
        <header>
          <h1 className="text-3xl font-semibold tracking-tight">Rally</h1>
          <p className="text-stone-500 mt-1">Your AI tennis memory coach</p>
        </header>

        <form onSubmit={submit} className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm space-y-3">
          <label className="block text-sm font-medium uppercase tracking-wide text-stone-400">
            How did today's session go?
          </label>
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            rows={4}
            placeholder="Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces."
            className="w-full rounded-lg border border-stone-200 p-3 text-sm focus:outline-none focus:ring-2 focus:ring-emerald-500"
          />
          <div className="flex items-center justify-between gap-3">
            <input
              type="date"
              value={playedAt}
              onChange={(e) => setPlayedAt(e.target.value)}
              className="rounded-lg border border-stone-200 p-2 text-sm text-stone-600"
            />
            <button
              type="submit"
              disabled={!note.trim() || submitting}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
            >
              {submitting ? 'Rally is reading…' : 'Log session'}
            </button>
          </div>
          {error && <p className="text-sm text-red-600 font-mono">{error}</p>}
        </form>

        {banner && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2 text-sm text-emerald-800">
            {banner}
          </div>
        )}

        <section className="space-y-4">
          <h2 className="text-sm font-medium uppercase tracking-wide text-stone-400">
            Journal {sessionsList.length > 0 && `· ${sessionsList.length} sessions`}
          </h2>
          {sessionsList.length === 0 && (
            <p className="text-sm text-stone-400">No sessions yet — log your first one above.</p>
          )}
          {sessionsList.map((s) => (
            <article key={s.id} className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm space-y-3">
              <div className="flex items-baseline justify-between">
                <time className="text-xs text-stone-400">
                  {s.played_at ?? s.created_at.slice(0, 10)}
                </time>
                {s.status === 'failed' && (
                  <span className="text-xs rounded-full bg-amber-100 text-amber-700 px-2 py-0.5">
                    saved — analysis pending
                  </span>
                )}
              </div>
              <p className="text-sm leading-relaxed whitespace-pre-wrap">{s.raw_note}</p>
              {s.observations.length > 0 && (
                <div>
                  <p className="text-xs font-medium uppercase tracking-wide text-stone-400 mb-2">
                    What Rally noticed
                  </p>
                  <ul className="flex flex-wrap gap-2">
                    {s.observations.map((o) => (
                      <li
                        key={o.id}
                        title={o.source_ref ?? undefined}
                        className="rounded-full border border-stone-200 bg-stone-50 px-3 py-1 text-xs"
                      >
                        <span className="font-medium text-emerald-700">{o.stroke}</span>
                        {o.outcome && <span className="text-stone-600"> · {o.outcome}</span>}
                        {o.error_pattern && (
                          <span className="text-amber-700"> · {o.error_pattern}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </article>
          ))}
        </section>
      </div>
    </main>
  )
}
