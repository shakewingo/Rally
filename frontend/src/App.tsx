import { useEffect, useState } from 'react'

// Day 0 status page: proves frontend -> FastAPI -> SQLite -> Qwen end-to-end.
// Replaced by the real dashboard on Day 4.

interface Health {
  status: string
  db: string
  tables: string[]
  consolidation_cursor: number | null
}

interface HelloQwen {
  model: string
  reply: string
}

export default function App() {
  const [health, setHealth] = useState<Health | null>(null)
  const [hello, setHello] = useState<HelloQwen | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    fetch('/api/health')
      .then((r) => r.json())
      .then(setHealth)
      .catch((e) => setError(String(e)))
    fetch('/api/hello-qwen')
      .then((r) => r.json())
      .then(setHello)
      .catch((e) => setError(String(e)))
  }, [])

  return (
    <main className="min-h-screen bg-stone-50 text-stone-900 flex items-center justify-center p-6">
      <div className="w-full max-w-xl space-y-6">
        <header>
          <h1 className="text-3xl font-semibold tracking-tight">Rally</h1>
          <p className="text-stone-500 mt-1">AI tennis memory coach — Day 0 skeleton</p>
        </header>

        <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-medium uppercase tracking-wide text-stone-400">Backend</h2>
          {health ? (
            <div className="mt-2 space-y-1 text-sm">
              <p>
                status <span className="font-mono text-emerald-600">{health.status}</span>
                {' · '}consolidation cursor{' '}
                <span className="font-mono">{health.consolidation_cursor}</span>
              </p>
              <p className="text-stone-500">
                {health.tables.length} tables: {health.tables.join(', ')}
              </p>
            </div>
          ) : (
            <p className="mt-2 text-sm text-stone-400">checking…</p>
          )}
        </section>

        <section className="rounded-xl border border-stone-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-medium uppercase tracking-wide text-stone-400">
            Qwen {hello ? `(${hello.model})` : ''}
          </h2>
          {hello ? (
            <p className="mt-2 text-sm leading-relaxed">{hello.reply}</p>
          ) : (
            <p className="mt-2 text-sm text-stone-400">calling…</p>
          )}
        </section>

        {error && (
          <p className="text-sm text-red-600 font-mono">{error}</p>
        )}
      </div>
    </main>
  )
}
