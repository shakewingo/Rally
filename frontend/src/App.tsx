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

interface Briefing {
  briefing_id: number
  content: string
  grounded_in: {
    focus: string | null
    scores: { dimension: string; score: number; delta: number }[]
    patterns: { statement: string; dimension: string; seen: number; strength: number }[]
  }
  created_at?: string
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
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [dupPrompt, setDupPrompt] = useState<
    { id: number; played_at: string | null; created_at: string }[] | null
  >(null)

  const refresh = () =>
    fetch('/api/sessions')
      .then((r) => r.json())
      .then(setSessionsList)
      .catch((e) => setError(String(e)))

  useEffect(() => {
    refresh()
    fetch('/api/briefing').then((r) => r.json()).then(setBriefing).catch(() => {})
  }, [])

  async function logSession(force: boolean) {
    const resp = await fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note, played_at: playedAt || null, force }),
    })
    if (resp.status === 409) {
      setDupPrompt((await resp.json()).detail.duplicates)
      return
    }
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    setNote('')
    setPlayedAt('')
    setDupPrompt(null)
    const cons = await fetch('/api/consolidate', { method: 'POST' })
    if (cons.ok) setBanner(formatDiff((await cons.json()).diff))
    const brief = await fetch('/api/briefing', { method: 'POST' })
    if (brief.ok) setBriefing(await brief.json())
    await refresh()
  }

  async function runLog(force: boolean) {
    setSubmitting(true)
    setError(null)
    try {
      await logSession(force)
    } catch (e) {
      setError(String(e))
    } finally {
      setSubmitting(false)
    }
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!note.trim() || submitting) return
    setDupPrompt(null)
    runLog(false)
  }

  return (
    <main className="min-h-screen bg-stone-50 text-stone-900 p-6">
      <div className="mx-auto w-full max-w-2xl space-y-8">
        <header>
          <h1 className="text-3xl font-semibold tracking-tight">Rally</h1>
          <p className="text-stone-500 mt-1">Your AI tennis memory coach</p>
        </header>

        {briefing && (
          <section className="rounded-xl border border-emerald-200 bg-emerald-50 p-5 space-y-3">
            <h2 className="text-xs font-medium uppercase tracking-wide text-emerald-700">
              Before your next session
            </h2>
            <p className="text-sm leading-relaxed text-stone-800 whitespace-pre-wrap">
              {briefing.content}
            </p>
            <div className="flex flex-wrap gap-2">
              {briefing.grounded_in.focus && (
                <span className="rounded-full bg-emerald-600 text-white px-2 py-0.5 text-xs">
                  focus: {briefing.grounded_in.focus}
                </span>
              )}
              {briefing.grounded_in.patterns.slice(0, 2).map((p, i) => (
                <span key={`p${i}`} className="rounded-full bg-white border border-emerald-300 px-2 py-0.5 text-xs text-emerald-800">
                  {p.dimension} ×{p.seen}
                </span>
              ))}
              {briefing.grounded_in.scores
                .filter((s) => s.delta !== 0)
                .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
                .slice(0, 3)
                .map((s) => (
                  <span key={s.dimension} className="rounded-full bg-white border border-emerald-300 px-2 py-0.5 text-xs text-stone-700">
                    {s.dimension} {s.score}
                    {s.delta > 0 ? '↑' : '↓'}
                  </span>
                ))}
            </div>
          </section>
        )}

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

        {dupPrompt && (
          <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900 space-y-2">
            <p>
              This looks identical to {dupPrompt.length > 1 ? 'sessions' : 'a session'} you already
              logged ({dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}).
              Log it anyway?
            </p>
            <div className="flex gap-2">
              <button
                onClick={() => runLog(true)}
                disabled={submitting}
                className="rounded-lg bg-amber-600 px-3 py-1 text-xs font-medium text-white disabled:opacity-40"
              >
                Log anyway
              </button>
              <button
                onClick={() => setDupPrompt(null)}
                disabled={submitting}
                className="rounded-lg border border-amber-300 px-3 py-1 text-xs text-amber-800"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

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
