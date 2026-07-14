import { useCallback } from 'react'
import { useSyncExternalStore } from 'react'
import { useLang } from './LangContext'
import { UI_ZH } from './ui-zh'

// --- In-memory cache (backed by localStorage) ---
//
// Key is versioned: earlier builds cached identity English (from a mangled
// single-batch request) and persisted it, which then permanently shadowed real
// translations. Bumping the version discards any such poisoned cache.

const CACHE_KEY = 'rally-zh-v3'

const cache = new Map<string, string>()
try {
  localStorage.removeItem('rally-zh') // drop the legacy (possibly poisoned) cache
  localStorage.removeItem('rally-zh-v2') // drop Alibaba-MT translations; re-fetch via Qwen-MT
  const stored = JSON.parse(localStorage.getItem(CACHE_KEY) || '{}')
  for (const [k, v] of Object.entries(stored)) {
    cache.set(k, v as string)
  }
} catch { /* ignore corrupt cache */ }

// Seed fixed UI chrome from the curated dictionary AFTER localStorage, so the
// hand-written translations always win over any stale/auto-translated value.
for (const [k, v] of Object.entries(UI_ZH)) cache.set(k, v)

function persist() {
  try {
    const obj: Record<string, string> = {}
    cache.forEach((v, k) => { obj[k] = v })
    localStorage.setItem(CACHE_KEY, JSON.stringify(obj))
  } catch { /* quota exceeded — keep in-memory cache only */ }
}

// --- Subscription for reactive re-renders ---

let version = 0
const listeners = new Set<() => void>()

function subscribe(cb: () => void) {
  listeners.add(cb)
  return () => { listeners.delete(cb) }
}

function getVersion() {
  return version
}

function notify() {
  version++
  listeners.forEach((cb) => cb())
}

// Text already containing Han characters is treated as already-Chinese (raw
// notes, or AI prose generated in Chinese) — never round-tripped to translation.
function hasHan(text: string): boolean {
  return /[一-鿿]/.test(text)
}

// --- Batch translation queue ---
//
// A single toggle can scroll the whole journal into view, so the pending set may
// hold 100+ strings. We split it into small chunks translated in PARALLEL and
// commit each chunk as it returns, so the UI fills in progressively instead of
// blocking on one giant (7–20s) request.

const CHUNK_SIZE = 24
let pending = new Set<string>()
let timer: ReturnType<typeof setTimeout> | null = null

async function translateChunk(texts: string[]) {
  try {
    const resp = await fetch('/api/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ texts }),
    })
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
    const { translations } = await resp.json()
    // Only cache REAL translations. If the backend returns an empty string or the
    // original text (Google failed / rate-limited that item), leave it uncached so
    // it retries next time instead of poisoning the cache with identity English.
    let wrote = false
    texts.forEach((src, i) => {
      const tr = translations[i]
      if (tr && tr !== src) { cache.set(src, tr); wrote = true }
    })
    if (wrote) {
      persist()
      notify() // reveal this chunk immediately; other chunks keep resolving
    }
  } catch {
    // Network error — keep showing originals, retry on next toggle
  }
}

function flush() {
  const texts = Array.from(pending)
  pending = new Set()
  if (texts.length === 0) return
  for (let i = 0; i < texts.length; i += CHUNK_SIZE) {
    void translateChunk(texts.slice(i, i + CHUNK_SIZE))
  }
}

function schedule(text: string) {
  if (cache.has(text) || pending.has(text)) return
  pending.add(text)
  if (timer) clearTimeout(timer)
  timer = setTimeout(flush, 100)
}

// --- Hook ---

export function useTranslate() {
  const { lang } = useLang()

  // Re-render when new translations arrive (version bumps)
  useSyncExternalStore(subscribe, getVersion)

  const t = useCallback(
    (text: string): string => {
      if (lang === 'en' || !text) return text
      if (hasHan(text)) return text // already Chinese — nothing to translate
      const cached = cache.get(text)
      if (cached !== undefined) return cached
      schedule(text)
      return text // fallback: show original while translation is in-flight
    },
    [lang],
  )

  return t
}