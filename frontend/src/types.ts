// Shared API shapes + display helpers for the Rally dashboard.

export interface Dim {
  dimension: string
  score: number
  delta: number
}

export interface Scores {
  dimensions: Dim[]
  overall: number
  streak: number
}

// Dual-axis focus (backend memory.get_focus / GET /api/focus).
export interface Focus {
  stroke: { dimension: string; score: number; top_patterns: { statement: string }[] } | null
  framework: { framework: string; health: number; band: string } | null
}

// Framework-axis health row (backend memory.framework_health / GET /api/frameworks).
export interface Framework {
  framework: string
  health: number
  severity: number
  band: string
  trend: number
  breadth: number
  concepts: { label: string; valence_state: string; severity: number }[]
}

// Durable pattern lifecycle — mirrors backend models.Status.
export type Status = 'active' | 'resolving' | 'resolved' | 'faded'
// Scout Report lifecycle tag — mirrors what backend memory._pattern_tag can emit.
export type Tag =
  | 'new' | 'reinforced' | 'improving' | 'resolving' | 'resolved'
  | 'relapsed' | 'reactivated' | 'fading' | 'faded'

export interface Pattern {
  id: number
  statement: string
  dimension: string
  severity: number
  reinforced_count: number
  status: Status
  seen: number
  tag: Tag
  last_change: string | null
  // Framework-axis membership (null until the slow loop clusters this pattern).
  concept: string | null
  framework: string | null
}

export interface Observation {
  id: number
  stroke: string
  situation: string | null
  outcome: string | null
  error_pattern: string | null
  confidence: number
  source_ref: string | null
}

// One count per backend Change event (consolidate._DIFF_KEYS).
export interface Consolidation {
  new: number
  reinforced: number
  improving: number
  resolved: number
  relapsed: number
  reactivated: number
  fading: number
  faded: number
}

export interface Session {
  id: number
  created_at: string
  played_at: string | null
  source: 'text' | 'video'
  raw_note: string
  media_ref: string | null
  status: 'pending' | 'ingested' | 'failed'
  error: string | null
  observations: Observation[]
  consolidation: Consolidation | null
}

// The bounded packet the briefing reasons over (backend memory.briefing_context).
export interface BriefingContext {
  focus: {
    stroke: { dimension: string; score: number } | null
    framework: { framework: string; health: number; band: string } | null
  }
  frameworks: {
    framework: string; health: number; band: string; trend: number
    concepts: { label: string; valence_state: string; severity: number }[]
  }[]
  scores: { dimension: string; score: number; delta: number }[]
  patterns: {
    active: { statement: string; dimension: string; severity: number; seen: number; tag: string }[]
    resolved: { statement: string; dimension: string }[]
    relapsed: { statement: string; dimension: string; severity: number }[]
  }
}

export interface Briefing {
  briefing_id: number
  content: string
  grounded_in: BriefingContext
  created_at?: string
}

// The six dimensions, in radar order (top, then clockwise).
export const DIM_ORDER = ['forehand', 'backhand', 'slice', 'volley', 'serve', 'competition']

const DIM_LABEL: Record<string, string> = {
  forehand: 'Forehand',
  backhand: 'Backhand',
  slice: 'Slice',
  volley: 'Volley',
  serve: 'Serve',
  competition: 'Match',
  general: 'General',
}
export const dimLabel = (d: string) => DIM_LABEL[d] ?? d.charAt(0).toUpperCase() + d.slice(1)

// Framework (mechanism-axis) slugs → readable labels. `focus` is now a framework key.
const FRAMEWORK_LABEL: Record<string, string> = {
  trunk_stability: 'Trunk stability',
  kinetic_chain: 'Kinetic chain',
  footwork_positioning: 'Footwork & positioning',
  contact_timing: 'Contact & timing',
  serve_mechanics: 'Serve mechanics',
}
export const frameworkLabel = (f: string) =>
  FRAMEWORK_LABEL[f] ?? f.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())

// Concept slug → readable label (framework-axis middle tier). Falls back to a
// de-slugged Title Case, so unseen concepts still render sensibly.
export const conceptLabel = (c: string) =>
  c.replace(/_/g, ' ').replace(/^\w/, (ch) => ch.toUpperCase())

// Framework band / concept valence share one categorical color scale.
const BAND_COLOR: Record<string, string> = {
  consolidated: 'var(--green)',
  improving: 'var(--blue)',
  weakness: 'var(--amber)',
  regressed: 'var(--clay)',
}
export const bandColor = (band: string) => BAND_COLOR[band] ?? 'var(--faint)'
export const bandLabel = (band: string) => band.charAt(0).toUpperCase() + band.slice(1)

// Signed-delta rendering — shared by the radar vertex chips (stroke deltas) and
// the framework trend arrows.
export function deltaColor(delta: number): string {
  if (delta > 0) return 'var(--green)'
  if (delta < 0) return 'var(--clay)'
  return 'var(--faint)'
}
export function deltaStr(delta: number): string {
  const n = Math.round(delta * 10) / 10
  if (n > 0) return `▲+${n}`
  if (n < 0) return `▼${n}`
  return '·'
}

// Lifecycle tag → { label, ink, bg }. One table for every Change/Tag value —
// shared by the Scout Report badges (Tag) and the Journal diff chips (Consolidation).
export const TAG_STYLE: Record<string, { label: string; ink: string; bg: string }> = {
  new: { label: 'new', ink: '#3a5fc4', bg: '#eaeff8' },
  reinforced: { label: 'strengthened', ink: '#3f8a5e', bg: '#edf4ee' },
  improving: { label: 'improving', ink: '#3f8a5e', bg: '#edf4ee' },
  resolving: { label: 'resolving', ink: '#3f8a5e', bg: '#edf4ee' },
  resolved: { label: 'resolved', ink: '#3f8a5e', bg: '#e6f1ea' },
  relapsed: { label: 'relapsed', ink: '#b0553f', bg: '#f6e7e1' },
  reactivated: { label: 'reactivated', ink: '#b07a3f', bg: '#f4ecdf' },
  fading: { label: 'fading', ink: '#9a8757', bg: '#f4efe2' },
  faded: { label: 'faded', ink: '#a8a29e', bg: '#f0ece4' },
}

// Journal diff chips, in display order — the Change events a consolidation reports.
export const DIFF_ORDER: (keyof Consolidation)[] = [
  'new', 'reinforced', 'improving', 'resolved', 'relapsed', 'reactivated', 'fading', 'faded',
]
