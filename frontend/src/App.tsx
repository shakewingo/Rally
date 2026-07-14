import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import type { Briefing, Focus, Framework, Lang, Pattern, Scores, Session } from './types'
import { DIFF_ORDER, dimLabel, frameworkLabel, tagLabel } from './types'
import Dashboard from './components/Dashboard'
import FloatingFeedback from './components/FloatingFeedback'
import TourOverlay from './components/TourOverlay'
import FloatingTourButton from './components/FloatingTourButton'
import InviteGate from './components/InviteGate'
import ScoutReport from './components/ScoutReport'
import Journal from './components/Journal'
import { useTranslate } from './useTranslate'
import { useLang } from './LangContext'

function formatDiff(d: Record<string, number>, lang: Lang): string {
  const parts = DIFF_ORDER.filter((k) => d[k]).map((k) => `${d[k]} ${tagLabel(k, lang)}`)
  if (parts.length) {
    return lang === 'zh'
      ? `Rally 更新了记忆 — ${parts.join(' · ')}`
      : `Rally updated its notes — ${parts.join(' · ')}`
  }
  return lang === 'zh' ? '已记录。本次没有记忆变化。' : 'Logged. No memory change this time.'
}

const MAX_MB = 100
const MAX_SECONDS = 60
const ALLOWED_EXTS = ['.mp4', '.mov', '.m4v', '.webm']

function precheckClip(file: File): Promise<string | null> {
  return new Promise((resolve) => {
    const name = file.name.toLowerCase()
    if (!ALLOWED_EXTS.some((e) => name.endsWith(e))) {
      return resolve(`Clip must be one of ${ALLOWED_EXTS.join(', ')}.`)
    }
    if (file.size > MAX_MB * 1024 * 1024) return resolve(`Clip is larger than ${MAX_MB} MB.`)
    const el = document.createElement('video')
    el.preload = 'metadata'
    el.onloadedmetadata = () => {
      URL.revokeObjectURL(el.src)
      if (el.duration > MAX_SECONDS) return resolve(`Clip is longer than ${MAX_SECONDS}s.`)
      resolve(null)
    }
    el.onerror = () => {
      URL.revokeObjectURL(el.src)
      resolve('Could not read this video file.')
    }
    el.src = URL.createObjectURL(file)
  })
}

function BriefingCard({ briefing, onRefresh, busy }: { briefing: Briefing; onRefresh: () => void; busy: boolean }) {
  const t = useTranslate()
  const { lang } = useLang()
  const g = briefing.grounded_in
  return (
    <section
      className="card p-6 rise"
      style={{ animationDelay: '180ms', background: 'linear-gradient(180deg,#f0f6f1,#fbf8f2 60%)', borderColor: '#d9e7dd' }}
    >
      <div className="flex items-center justify-between">
        <div className="eyebrow" style={{ color: 'var(--green)' }}>{t('Before your next session')}</div>
        <button onClick={onRefresh} disabled={busy} className="chip disabled:opacity-50" style={{ color: 'var(--muted)', fontWeight: 500 }}>
          {busy ? t('writing…') : t('↻ refresh')}
        </button>
      </div>
      <h2 className="heading mt-1" style={{ color: 'var(--ink)' }}>{t('Briefing')}</h2>
      <p className="body mt-1.5 whitespace-pre-wrap">{t(briefing.content)}</p>
      <div className="flex flex-wrap gap-2 mt-4">
        {g.focus?.framework && (
          <span className="chip text-white px-2.5 py-1 rounded-full" style={{ background: 'var(--green)' }}>
            {lang === 'zh' ? '重点：' : 'focus: '}{frameworkLabel(g.focus.framework.framework, lang)}
          </span>
        )}
        {g.focus?.stroke && (
          <span className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid #d9e7dd', color: 'var(--green)' }}>
            {lang === 'zh' ? '技术：' : 'stroke: '}{dimLabel(g.focus.stroke.dimension, lang)}
          </span>
        )}
        {(g.patterns?.active ?? []).slice(0, 2).map((p, i) => (
          <span key={`p${i}`} className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid #d9e7dd', color: '#3f8a5e' }}>
            {dimLabel(p.dimension, lang)} ×{p.seen}
          </span>
        ))}
        {g.scores
          .filter((s) => s.delta !== 0)
          .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
          .slice(0, 3)
          .map((s) => (
            <span key={s.dimension} className="chip px-2.5 py-1 rounded-full" style={{ background: '#fff', border: '1px solid var(--line)', color: 'var(--muted)' }}>
              {dimLabel(s.dimension, lang)} {s.score}
              {s.delta > 0 ? '↑' : '↓'}
            </span>
          ))}
      </div>
    </section>
  )
}

export default function App() {
  const t = useTranslate()
  const { lang, toggleLang } = useLang()

  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en'
  }, [lang])

  const [scores, setScores] = useState<Scores | null>(null)
  const [focus, setFocus] = useState<Focus | null>(null)
  const [frameworks, setFrameworks] = useState<Framework[]>([])
  const [patterns, setPatterns] = useState<Pattern[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [briefing, setBriefing] = useState<Briefing | null>(null)
  const [note, setNote] = useState('')
  const [playedAt, setPlayedAt] = useState('')
  const [mode, setMode] = useState<'text' | 'clip'>('text')
  const [clipUrl, setClipUrl] = useState('')
  const [clipFile, setClipFile] = useState<File | null>(null)
  const [clipError, setClipError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [banner, setBanner] = useState<string | null>(null)
  const [briefingBusy, setBriefingBusy] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const [pendingDelete, setPendingDelete] = useState<number | null>(null)
  const [dupPrompt, setDupPrompt] = useState<
    { id: number; played_at: string | null; created_at: string }[] | null
  >(null)
  const [locked, setLocked] = useState(false)
  const [tourOpen, setTourOpen] = useState(false)

  const loadScores = () => fetch('/api/scores').then((r) => r.json()).then(setScores).catch(() => {})
  const loadFocus = () => fetch('/api/focus').then((r) => r.json()).then(setFocus).catch(() => {})
  const loadFrameworks = () => fetch('/api/frameworks').then((r) => r.json()).then(setFrameworks).catch(() => {})
  const loadPatterns = () => fetch('/api/patterns?include_faded=1').then((r) => r.json()).then(setPatterns).catch(() => {})
  const loadSessions = () => fetch('/api/sessions').then((r) => r.json()).then(setSessions).catch(() => {})
  const loadBriefing = () => fetch('/api/briefing').then((r) => r.json()).then(setBriefing).catch(() => {})
  const loadAll = () => {
    loadScores(); loadFocus(); loadFrameworks(); loadPatterns(); loadSessions(); loadBriefing()
  }

  useEffect(() => {
    // Probe a protected endpoint; a 403 means the beta gate is on and we're not unlocked.
    fetch('/api/scores').then((r) => {
      if (r.status === 403) {
        setLocked(true)
        return
      }
      loadScores()
      loadFocus()
      loadFrameworks()
      loadPatterns()
      loadSessions()
      loadBriefing()
    }).catch(() => {})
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
    if (cons.ok) setBanner(formatDiff((await cons.json()).diff, lang))
    const brief = await fetch('/api/briefing', { method: 'POST' })
    if (brief.ok) setBriefing(await brief.json())
    await Promise.all([loadScores(), loadFocus(), loadFrameworks(), loadPatterns(), loadSessions()])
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

  async function pollSession(id: number, timeoutMs = 120_000): Promise<Session | null> {
    const deadline = Date.now() + timeoutMs
    while (Date.now() < deadline) {
      const r = await fetch('/api/sessions')
      if (!r.ok) break
      const sessions: Session[] = await r.json()
      const s = sessions.find((s) => s.id === id)
      if (!s) return null
      if (s.status === 'ingested') return s
      if (s.status === 'failed') return s
      await new Promise((resolve) => setTimeout(resolve, 3000))
    }
    return null
  }

  async function logClip() {
    let videoUrl = clipUrl.trim()
    if (clipFile) {
      const form = new FormData()
      form.append('file', clipFile)
      const up = await fetch('/api/uploads', { method: 'POST', body: form })
      if (!up.ok) throw new Error((await up.json()).detail ?? `upload failed (HTTP ${up.status})`)
      videoUrl = (await up.json()).video_url
    }
    let resp = await fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_url: videoUrl, played_at: playedAt || null }),
    })
    if (resp.status === 409) {
      resp = await fetch('/api/sessions', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ video_url: videoUrl, played_at: playedAt || null, force: true }),
      })
    }
    if (!resp.ok) {
      const body = await resp.json().catch(() => ({}))
      throw new Error(typeof body.detail === 'string' ? body.detail : (body.detail?.message ?? `HTTP ${resp.status}`))
    }
    const created: Session = await resp.json()
    setClipUrl('')
    setClipFile(null)
    setPlayedAt('')
    setClipError(null)
    // Refresh sessions immediately so the user sees the pending entry.
    await loadSessions()
    // Wait for extraction to finish (polling every 3s).
    const final = await pollSession(created.id)
    if (final && final.status === 'ingested') {
      const cons = await fetch('/api/consolidate', { method: 'POST' })
      if (cons.ok) setBanner(formatDiff((await cons.json()).diff, lang))
      const brief = await fetch('/api/briefing', { method: 'POST' })
      if (brief.ok) setBriefing(await brief.json())
      await Promise.all([loadScores(), loadFocus(), loadFrameworks(), loadPatterns(), loadSessions()])
    } else {
      await loadSessions()
      if (final?.status === 'failed') {
        setBanner(lang === 'zh' ? '视频分析失败 — 点击 ↻ 重试' : 'Analysis failed — click ↻ retry')
      } else {
        setBanner(lang === 'zh' ? '视频分析超时 — 稍后刷新页面' : 'Analysis timed out — refresh the page')
      }
    }
  }

  async function runClip() {
    setSubmitting(true)
    setError(null)
    setClipError(null)
    try {
      await logClip()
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
      /* ignore */
    } finally {
      setBriefingBusy(false)
    }
  }

  async function retrySession(id: number) {
    setRetrying(true)
    setError(null)
    try {
      const r = await fetch(`/api/sessions/${id}/retry`, { method: 'POST' })
      if (!r.ok) {
        const body = await r.json().catch(() => ({}))
        throw new Error(body.detail ?? `HTTP ${r.status}`)
      }
      await loadSessions()
      // Re-consolidate so the newly extracted observations pick up patterns.
      const cons = await fetch('/api/consolidate', { method: 'POST' })
      if (cons.ok) setBanner(formatDiff((await cons.json()).diff, lang))
      const brief = await fetch('/api/briefing', { method: 'POST' })
      if (brief.ok) setBriefing(await brief.json())
      await Promise.all([loadScores(), loadFocus(), loadFrameworks(), loadPatterns()])
    } catch (e) {
      setError(String(e))
    } finally {
      setRetrying(false)
    }
  }

  async function deleteSession(id: number) {
    setPendingDelete(null)
    setDeleting(true)
    setError(null)
    try {
      const r = await fetch(`/api/sessions/${id}`, { method: 'DELETE' })
      if (!r.ok) throw new Error(`HTTP ${r.status}`)
      await Promise.all([loadScores(), loadFocus(), loadFrameworks(), loadPatterns(), loadSessions(), loadBriefing()])
    } catch (e) {
      setError(String(e))
    } finally {
      setDeleting(false)
    }
  }

  if (locked) return <InviteGate onUnlock={() => { setLocked(false); loadAll() }} />

  return (
    <main className="min-h-screen px-5 py-10">
      <div className="mx-auto w-full max-w-5xl space-y-4">
        <header className="rise flex items-end justify-between">
          <div>
            <h1 className="display">Rally</h1>
            <p className="caption mt-1.5">{t('Your tennis game, remembered.')}</p>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={toggleLang}
              className="chip rounded-md px-2.5 py-1 text-[13px] font-semibold transition-colors"
              style={{
                border: '1px solid var(--line)',
                color: 'var(--ink)',
                background: lang === 'zh' ? 'var(--line)' : 'transparent',
              }}
              title={lang === 'en' ? 'Switch to Chinese' : '切换到英文'}
            >
              {lang === 'en' ? 'EN / 中' : '中 / EN'}
            </button>
            <div className="eyebrow hidden sm:block">{t('memory-first coach')}</div>
          </div>
        </header>

        {scores && (
          <div data-tour="dashboard">
            <Dashboard scores={scores} focus={focus} frameworks={frameworks} />
          </div>
        )}

        {/* Diff banner — the memory-loop money-shot, promoted to a full-width toast */}
        {banner && (
          <div className="diff-banner rise" style={{ animationDelay: '160ms' }}>
            {banner}
          </div>
        )}

        {briefing ? (
          <div data-tour="briefing">
            <BriefingCard briefing={briefing} onRefresh={genBriefing} busy={briefingBusy} />
          </div>
        ) : (
          <section className="card p-6 rise" data-tour="briefing" style={{ animationDelay: '180ms' }}>
            <div className="eyebrow" style={{ color: 'var(--green)' }}>{t('Before your next session')}</div>
            <h2 className="heading mt-1">{t('Briefing')}</h2>
            <p className="caption mt-1">
              {t('No briefing yet — Rally writes one from your current memory (top patterns, scores, focus). It appears automatically after you log a session, or generate one now.')}
            </p>
            <button
              onClick={genBriefing}
              disabled={briefingBusy}
              className="mt-3 rounded-lg px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40"
              style={{ background: 'var(--green)' }}
            >
              {briefingBusy ? t('Writing…') : t('Generate briefing')}
            </button>
          </section>
        )}

        {/* Log a session */}
        <section className="card p-6 rise" data-tour="log" style={{ animationDelay: '260ms' }}>
          <h2 className="heading">{t('Log a Session')}</h2>
          <p className="caption mt-0.5">
            {t('Jot down what you worked on. Rally reads between the lines.')}
          </p>

          <div className="flex items-center gap-1 mt-3 mb-3">
            {(['text', 'clip'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => { setMode(m); setError(null); setDupPrompt(null) }}
                className="chip px-3 py-1 rounded-full"
                style={mode === m
                  ? { background: 'var(--ink)', color: '#fff' }
                  : { border: '1px solid var(--line)', color: 'var(--muted)' }}
              >
                {m === 'text' ? t('Text note') : t('Video clip')}
              </button>
            ))}
          </div>

          {mode === 'text' ? (
            <form onSubmit={submit} className="space-y-3">
              <textarea
                value={note}
                onChange={(e) => setNote(e.target.value)}
                rows={3}
                placeholder={t('Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces.')}
                className="body w-full rounded-xl p-3.5 focus:outline-none focus:ring-2"
                style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
              />
              <div className="flex items-center justify-between gap-3">
                <input
                  type="date"
                  value={playedAt}
                  onChange={(e) => setPlayedAt(e.target.value)}
                  className="chip rounded-lg px-3 py-2"
                  style={{ border: '1px solid var(--line)', background: '#fffdf8', color: 'var(--muted)', fontWeight: 500 }}
                />
                <button
                  type="submit"
                  disabled={!note.trim() || submitting}
                  className="rounded-lg px-5 py-2.5 text-[13px] font-semibold text-white transition-opacity disabled:opacity-40"
                  style={{ background: 'var(--ink)' }}
                >
                  {submitting ? t('Rally is reading…') : t('Add log')}
                </button>
              </div>
              {error && <p className="chip" style={{ color: 'var(--clay)', fontWeight: 500 }}>{error}</p>}
            </form>
          ) : (
            <div className="space-y-3">
              <div
                className="w-full flex items-center gap-3 rounded-lg pl-1.5 pr-3 py-1.5"
                style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
              >
                <label
                  className="chip px-3 py-2 rounded-md cursor-pointer shrink-0"
                  style={{ background: 'var(--ink)', color: '#fff' }}
                >
                  {t('Choose clip')}
                  <input
                    type="file"
                    accept="video/*"
                    onChange={async (e) => {
                      const f = e.target.files?.[0] ?? null
                      setClipError(null)
                      if (f) {
                        const err = await precheckClip(f)
                        if (err) { setClipError(err); setClipFile(null); return }
                      }
                      setClipFile(f)
                    }}
                    className="sr-only"
                  />
                </label>
                <span
                  className="caption flex-1 truncate"
                  style={{ color: clipFile ? 'var(--ink)' : 'var(--faint)' }}
                >
                  {clipFile ? clipFile.name : t('No clip chosen')}
                </span>
                {clipFile && (
                  <button
                    type="button"
                    onClick={() => setClipFile(null)}
                    className="chip leading-none shrink-0"
                    style={{ color: 'var(--faint)', fontWeight: 500, fontSize: 13 }}
                    aria-label="Remove selected clip"
                  >
                    ×
                  </button>
                )}
              </div>
              <div className="chip" style={{ color: 'var(--faint)', fontWeight: 500 }}>
                {t('Tennis clip · mp4/mov · ≤ 60s · ≤ 100 MB · 480–2560px · Rally samples ~2 frames/sec')}
              </div>
              <input
                type="url"
                value={clipUrl}
                onChange={(e) => setClipUrl(e.target.value)}
                placeholder={t('…or paste a public https://…/clip.mp4 URL')}
                className="body w-full rounded-lg px-3 py-2"
                style={{ border: '1px solid var(--line)', background: '#fffdf8' }}
                disabled={!!clipFile}
              />
              <div className="flex items-center justify-between gap-3">
                <input
                  type="date"
                  value={playedAt}
                  onChange={(e) => setPlayedAt(e.target.value)}
                  className="chip rounded-lg px-3 py-2"
                  style={{ border: '1px solid var(--line)', background: '#fffdf8', color: 'var(--muted)', fontWeight: 500 }}
                />
                <button
                  type="button"
                  onClick={runClip}
                  disabled={submitting || (!clipFile && !clipUrl.trim())}
                  className="rounded-lg px-5 py-2.5 text-[13px] font-semibold text-white transition-opacity disabled:opacity-40"
                  style={{ background: 'var(--ink)' }}
                >
                  {submitting ? t('Rally is watching…') : t('Add log')}
                </button>
              </div>
              {clipError && <p className="chip" style={{ color: 'var(--clay)', fontWeight: 500 }}>{clipError}</p>}
              {error && <p className="chip" style={{ color: 'var(--clay)', fontWeight: 500 }}>{error}</p>}
            </div>
          )}

          {dupPrompt && (
            <div className="mt-3 rounded-xl px-4 py-3 caption" style={{ border: '1px solid #e3d6b8', background: '#f8f2e2', color: '#6b5d38' }}>
              <p>
                {dupPrompt.length > 1
                  ? t(`This looks identical to sessions you already logged (${dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}). Log it anyway?`)
                  : t(`This looks identical to a session you already logged (${dupPrompt.map((d) => d.played_at ?? d.created_at.slice(0, 10)).join(', ')}). Log it anyway?`)}
              </p>
              <div className="flex gap-2 mt-2.5">
                <button
                  onClick={() => runLog(true)}
                  disabled={submitting}
                  className="rounded-lg px-3 py-1.5 text-[12px] font-semibold text-white disabled:opacity-40"
                  style={{ background: '#9a8757' }}
                >
                  {t('Log anyway')}
                </button>
                <button
                  onClick={() => setDupPrompt(null)}
                  disabled={submitting}
                  className="rounded-lg px-3 py-1.5 text-[12px]"
                  style={{ border: '1px solid #e3d6b8', color: '#6b5d38' }}
                >
                  {t('Dismiss')}
                </button>
              </div>
            </div>
          )}
        </section>

        <section className="grid gap-4 lg:grid-cols-2 lg:h-[600px]">
          <div data-tour="scout-report" className="h-full"><ScoutReport patterns={patterns} /></div>
          <div data-tour="journal" className="h-full">
            <Journal sessions={sessions} onDelete={setPendingDelete} onRetry={retrySession} deleting={deleting} retrying={retrying} />
          </div>
        </section>

        <footer className="pt-2 pb-6 text-center">
          <span className="eyebrow">{t('Rally · session 1 gives generic tips · session 8 knows your game')}</span>
        </footer>
      </div>

      {pendingDelete && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center"
          style={{ background: 'rgba(0,0,0,0.25)' }}
          onClick={() => setPendingDelete(null)}
        >
          <div
            className="mx-4 rounded-2xl p-6 max-w-sm w-full"
            style={{ background: 'var(--card)', boxShadow: '0 16px 48px rgba(0,0,0,0.15)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <p className="heading" style={{ fontSize: 17, lineHeight: 1.35 }}>
              {t('Delete this session?')}
            </p>
            <p className="caption mt-2 leading-relaxed" style={{ color: 'var(--faint)' }}>
              {t('Scores will be recalculated. Pattern and concept states may be preserved because state transitions are path-dependent and will self-heal in future sessions.')}
            </p>
            <div className="flex gap-2.5 mt-5 justify-end">
              <button
                onClick={() => setPendingDelete(null)}
                disabled={deleting}
                className="rounded-lg px-4 py-2 text-[13px] font-semibold disabled:opacity-40"
                style={{ border: '1px solid var(--line)', color: 'var(--ink)' }}
              >
                {t('Cancel')}
              </button>
              <button
                onClick={() => deleteSession(pendingDelete)}
                disabled={deleting}
                className="rounded-lg px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40"
                style={{ background: '#c44' }}
              >
                {deleting ? t('Deleting…') : t('Delete')}
              </button>
            </div>
          </div>
        </div>
      )}
      <FloatingFeedback />
      <FloatingTourButton onClick={() => setTourOpen(true)} />
      {tourOpen && <TourOverlay onClose={() => setTourOpen(false)} />}
    </main>
  )
}