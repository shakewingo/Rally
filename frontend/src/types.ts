// Shared API shapes + display helpers for the Rally dashboard.

export interface Dim {
  dimension: string
  score: number
  delta: number
}

export interface Scores {
  dimensions: Dim[]
  overall: number
  focus: string | null
  streak: number
}

export interface Pattern {
  id: number
  statement: string
  dimension: string
  strength: number
  reinforced_count: number
  status: 'active' | 'faded' | 'resolved'
  seen: number
  tag: 'new' | 'reinforced' | 'fading' | 'resolved' | 'faded'
  last_change: string | null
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

export interface Consolidation {
  new: number
  reinforced: number
  decayed: number
  faded: number
  resolved: number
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

export interface Briefing {
  briefing_id: number
  content: string
  grounded_in: {
    focus: string | null
    scores: { dimension: string; score: number; delta: number }[]
    patterns: { statement: string; dimension: string; seen: number; strength: number }[]
  }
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

// Scout Report tag → { label, ink, bg }.
export const TAG_STYLE: Record<string, { label: string; ink: string; bg: string }> = {
  new: { label: 'new', ink: '#3a5fc4', bg: '#eaeff8' },
  reinforced: { label: 'strengthened', ink: '#3f8a5e', bg: '#edf4ee' },
  fading: { label: 'fading', ink: '#9a8757', bg: '#f4efe2' },
  resolved: { label: 'resolved', ink: '#3f8a5e', bg: '#e6f1ea' },
  faded: { label: 'faded', ink: '#a8a29e', bg: '#f0ece4' },
}
