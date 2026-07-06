import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { Briefing, Pattern, Scores, Session } from './types'
import { dimLabel } from './types'
import Dashboard from './components/Dashboard'
import ScoutReport from './components/ScoutReport'
import Journal from './components/Journal'

function formatDiff(d: Record<string, number>): string {
  const parts: string[] = []
  if (d.new) parts.push(`${d.new} new`)
  if (d.reinforced) parts.push(`${d.reinforced} reinforced`)
  if (d.faded) parts.push(`${d.faded} fading`)
  if (d.resolved) parts.push(`✓ ${d.resolved} improved`)
  return parts.length
    ? `Rally updated its notes — ${parts.join(' · ')}`
    : 'Logged. No memory change this time.'
}

function BriefingCard({ briefing, onRefresh, busy }: { briefing: Briefing; onRefresh: () => void; busy: boolean }) {
  const g = briefing.grounded_in
  return (
    <section
      className="card p-6 rise"
      style={{ animationDelay: '180ms', background: 'linear-gradient(180deg,#f0f6f1,#fbf8f2 60%)', borderColor: '#d9e7dd' }}
    >
      <div className="flex items-center justify-between">
        <div className="eyebrow" style={{ color: 'var(--green)' }}>Before your next session</div>
        <button onClick={onRefresh} disabled={busy} className="mono text-[10px] disabled:opacity-50" style={{ color: 'var(--muted)' }}>
          {busy ? 'writing…' : '↻ refresh'}
        </button>
      </div>
      <p className="text-[15px] leading-relaxed mt-2 whitespace-pre-wrap">{briefing.content}</p>
      <div className="flex flex-wrap gap-2 mt-4">
        {g.focus && (
          <span className="mono text-[11px] font-semibold text-white px-2.5 py-1 rounded-full" style={{ background: 'var(--green)' }}>
            focus: {dimLabel(g.focus)}
          </span>
        )}
        {g.patterns.slice(0, 2).map((p, i) => (
          <span key={`p${i}`} className="mono text-[11px] px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid #d9e7dd', color: '#3f8a5e' }}>
            {dimLabel(p.dimension)} ×{p.seen}
          </span>
        ))}
        {g.scores
          .filter((s) => s.delta !== 0)
          .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
          .slice(0, 3)
          .map((s) => (
            <span key={s.dimension} className="mono text-[11px] px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid var(--line)', color: 'var(--muted)' }}>
              {dimLabel(s.dimension)} {s.score}
              {s.delta > 0 ? '↑' : '↓'}
            </span>
          ))}
      </div>
    </section>
  )
}

export default function App() {
  const [scores, setScores] = useState<Scores | null>(null)
  const [patterns, setPatterns] = useState<Pattern[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [note, setNote] = useState('')
  const [playedAt, setPlayedAt] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(null)
  const [briefingBusy, setBriefingBusy] = useState(false)
  const [dupPrompt, setDupPrompt] = useState<
    { id: number; played_at: string | null; created_at: string }[] | null
  >(null)

  const loadScores = () => fetch('/api/scores').then((r) => r.json()).then(setScores).catch(() => {})
  const loadPatterns = () => fetch('/api/patterns').then((r) => r.json()).then(setPatterns).catch(() => {})
  const loadSessions = () => fetch('/api/sessions').then((r) => r.json()).then(setSessions).catch(() => {})
  const loadBriefing = () => fetch('/api/briefing').then((r) => r.json()).then(setBriefing).catch(() => {})

  useEffect(() => {
    loadScores()
    loadPatterns()
    loadSessions()
    loadBriefing()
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
    await Promise.all([loadScores(), loadPatterns(), loadSessions()])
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

  async function genBriefing() {
    setBriefingBusy(true)
    try {
      const r = await fetch('/api/briefing', { method: 'POST' })
      if (r.ok) setBriefing(await r.json())
    } catch {
      /* ignore — the card stays in its current state */
    } finally {
      setBriefingBusy(false)
    }
  }

  return (
    <main className="min-h-screen px-5 py-10">
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <header className="rise flex items-end justify-between">
          <div>
            <h1 className="text-[26px] font-bold tracking-tight leading-none">Rally</h1>
            <p className="text-sm mt-1.5" style={{ color: 'var(--muted)' }}>Your tennis game, remembered.</p>
          </div>
          <div className="eyebrow hidden sm:block">memory-first coach</div>
        </header>

        {scores && <Dashboard scores={scores} />}

        {briefing ? (
          <BriefingCard briefing={briefing} onRefresh={genBriefing} busy={briefingBusy} />
        ) : (
          <section className="card p-6 rise" style={{ animationDelay: '180ms' }}>
            <div className="eyebrow" style={{ color: 'var(--green)' }}>Before your next session</div>
            <p className="text-[14px] mt-2" style={{ color: 'var(--muted)' }}>
              No briefing yet — Rally writes one from your current memory (top patterns, scores, focus).
              It appears automatically after you log a session, or generate one now.
            </p>
            <button
              onClick={genBriefing}
              disabled={briefingBusy}
              className="mt-3 rounded-lg px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40"
              style={{ background: 'var(--green)' }}
            >
              {briefingBusy ? 'Writing…' : 'Generate briefing'}
            </button>
          </section>
        )}

        {/* Log a session */}
        <section className="card p-6 rise" style={{ animationDelay: '260ms' }}>
          <form onSubmit={submit} className="space-y-3">
            <div className="flex items-baseline justify-between">
              <label className="eyebrow">Log a session</label>
              {banner && <span className="mono text-[11px]" style={{ color: 'var(--green)' }}>{banner}</span>}
            </div>
            <textarea
              value={note}
              onChange={(e) => setNote(e.target.value)}
              rows={3}
              placeholder="Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces."
              className="w-full rounded-xl p-3.5 text-[14px] leading-relaxed focus:outline-none focus:ring-2"
              style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
            />
            <div className="flex items-center justify-between gap-3">
              <input
                type="date"
                value={playedAt}
                onChange={(e) => setPlayedAt(e.target.value)}
                className="mono rounded-lg px-3 py-2 text-[13px]"
                style={{ border: '1px solid var(--line)', background: '#fffdf8', color: 'var(--muted)' }}
              />
              <button
                type="submit"
                disabled={!note.trim() || submitting}
                className="rounded-lg px-5 py-2.5 text-[13px] font-semibold text-white transition-opacity disabled:opacity-40"
                style={{ background: 'var(--ink)' }}
              >
                {submitting ? 'Rally is reading…' : 'Log session'}
              </button>
            </div>
            {error && <p className="mono text-[12px]" style={{ color: 'var(--clay)' }}>{error}</p>}
          </form>

          {dupPrompt && (
            <div className="mt-3 rounded-xl px-4 py-3 text-[13px]" style={{ border: '1px solid #e3d6b8', background: '#f8f2e2', color: '#6b5d38' }}>
              <p>
                This looks identical to {dupPrompt.length > 1 ? 'sessions' : 'a session'} you already logged (
                {dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}). Log it anyway?
              </p>
              <div className="flex gap-2 mt-2.5">
                <button
                  onClick={() => runLog(true)}
                  disabled={submitting}
                  className="rounded-lg px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-40"
                  style={{ background: '#9a8757' }}
                >
                  Log anyway
                </button>
                <button
                  onClick={() => setDupPrompt(null)}
                  disabled={submitting}
                  className="rounded-lg px-3 py-1.5 text-[12px]"
                  style={{ border: '1px solid #e3d6b8', color: '#6b5d38' }}
                >
                  Dismiss
                </button>
              </div>
            </div>
          )}
        </section>

        <section className="grid gap-4 lg:grid-cols-2 lg:h-[600px]">
          <ScoutReport patterns={patterns} />
          <Journal sessions={sessions} />
        </section>

        <footer className="pt-2 pb-6 text-center">
          <span className="eyebrow">Rally · session 1 gives generic tips · session 8 knows your game</span>
        </footer>
      </div>
    </main>
  )
}
