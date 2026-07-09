import { useState } from 'react'
import type { Dim, Focus, Framework, Scores } from '../types'
import {
  DIM_ORDER, bandColor, bandLabel, conceptLabel, deltaColor, deltaStr, dimLabel, frameworkLabel,
} from '../types'

// ---- Radar (custom SVG hexagon; full aesthetic control) ----

const CX = 140
const CY = 150
const R = 84

function point(i: number, radius: number): [number, number] {
  const a = ((-90 + i * 60) * Math.PI) / 180
  return [CX + radius * Math.cos(a), CY + radius * Math.sin(a)]
}

function Radar({ dims }: { dims: Dim[] }) {
  const byName = Object.fromEntries(dims.map((d) => [d.dimension, d]))
  const rings = [0.25, 0.5, 0.75, 1].map((lvl) =>
    DIM_ORDER.map((_, i) => point(i, R * lvl).join(',')).join(' '),
  )
  const pts = DIM_ORDER.map((name, i) => point(i, (R * (byName[name]?.score ?? 0)) / 100))
  const poly = pts.map((p) => p.join(',')).join(' ')

  return (
    <svg viewBox="0 0 280 300" className="w-full max-w-[320px] mx-auto">
      {rings.map((p, i) => (
        <polygon key={i} points={p} fill="none" stroke="var(--line)" strokeWidth="1" />
      ))}
      {DIM_ORDER.map((_, i) => {
        const [x, y] = point(i, R)
        return <line key={i} x1={CX} y1={CY} x2={x} y2={y} stroke="var(--line)" strokeWidth="1" />
      })}
      <polygon
        className="radar-draw"
        points={poly}
        fill="rgba(63,138,94,0.14)"
        stroke="var(--green)"
        strokeWidth="2"
        strokeLinejoin="round"
      />
      {pts.map((p, i) => (
        <circle key={i} cx={p[0]} cy={p[1]} r="3" fill="var(--green)" />
      ))}
      {DIM_ORDER.map((name, i) => {
        const [x, y] = point(i, R + 26)
        const d = byName[name]
        return (
          <text key={name} x={x} y={y} textAnchor="middle" dominantBaseline="middle">
            <tspan x={x} dy="-0.5em" className="radar-label">{dimLabel(name)}</tspan>
            <tspan x={x} dy="1.1em" className="mono" style={{ fontSize: 9, fill: 'var(--ink)' }}>
              {(d?.score ?? 0).toFixed(0)}
            </tspan>
            <tspan dx="3" className="mono" style={{ fontSize: 9, fontWeight: 600, fill: deltaColor(d?.delta ?? 0) }}>
              {deltaStr(d?.delta ?? 0)}
            </tspan>
          </text>
        )
      })}
    </svg>
  )
}

// ---- Circular progress ring ----

function Ring({ value, size = 58, stroke = 6, color = 'var(--green)', label }: {
  value: number; size?: number; stroke?: number; color?: string; label?: string
}) {
  const r = (size - stroke) / 2
  const c = 2 * Math.PI * r
  const pct = Math.max(0, Math.min(1, value / 100))
  return (
    <div className="relative shrink-0" style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="#ece2d2" strokeWidth={stroke} />
        <circle
          cx={size / 2} cy={size / 2} r={r} fill="none" stroke={color} strokeWidth={stroke}
          strokeLinecap="round" strokeDasharray={`${c * pct} ${c}`}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-[15px] font-bold leading-none">{Math.round(value)}</span>
        {label && <span className="eyebrow mt-[3px]" style={{ fontSize: 7 }}>{label}</span>}
      </div>
    </div>
  )
}

// ---- Axis accent bar (distinguishes the two 'game at a glance' cards) ----

function AccentBar({ color }: { color: string }) {
  return <div style={{ width: 28, height: 3, borderRadius: 2, background: color }} />
}

// ---- Band / valence chip ----

function BandChip({ band }: { band: string }) {
  return (
    <span
      className="mono shrink-0"
      style={{ fontSize: 10, fontWeight: 600, color: bandColor(band), background: '#00000008', padding: '2px 7px', borderRadius: 6 }}
    >
      {bandLabel(band)}
    </span>
  )
}

// ---- Framework row (health bar + trend + band, expandable to concepts) ----

function FrameworkRow({ f }: { f: Framework }) {
  const [open, setOpen] = useState(false)
  const color = bandColor(f.band)
  const hasConcepts = f.concepts.length > 0

  return (
    <div>
      <button
        type="button"
        onClick={() => hasConcepts && setOpen((v) => !v)}
        className="w-full text-left"
        style={{ cursor: hasConcepts ? 'pointer' : 'default' }}
        aria-expanded={open}
      >
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-medium flex-1 truncate">{frameworkLabel(f.framework)}</span>
          {hasConcepts ? <BandChip band={f.band} /> : (
            <span className="mono text-[10px]" style={{ color: 'var(--faint)' }}>no concepts yet</span>
          )}
          {hasConcepts && (
            <span className="mono text-[11px] w-3 text-center" style={{ color: 'var(--faint)' }}>
              {open ? '▾' : '▸'}
            </span>
          )}
        </div>
        <div className="mt-1.5 flex items-center gap-3">
          <div className="flex-1 h-2 rounded-full overflow-hidden" style={{ background: '#efe8dc' }}>
            <div className="h-full rounded-full grow-bar" style={{ width: `${f.health}%`, background: color }} />
          </div>
          <div className="shrink-0 text-right mono tabular-nums whitespace-nowrap" style={{ minWidth: 68 }}>
            <span className="text-[13px]">{f.health.toFixed(0)}</span>
            <span className="ml-1.5 text-[10px] font-semibold" style={{ color: deltaColor(f.trend) }}>
              {deltaStr(f.trend)}
            </span>
          </div>
        </div>
      </button>

      {open && hasConcepts && (
        <div className="mt-2 ml-1 pl-3 space-y-1.5" style={{ borderLeft: '1px solid var(--line)' }}>
          {f.concepts.map((c) => (
            <div key={c.label} className="flex items-center gap-2">
              <span className="text-[12px] flex-1 truncate">{conceptLabel(c.label)}</span>
              <span className="mono text-[10px] font-semibold" style={{ color: bandColor(c.valence_state) }}>
                {bandLabel(c.valence_state)}
              </span>
              <span className="mono text-[10px] tabular-nums" style={{ color: 'var(--faint)', minWidth: 26 }}>
                {c.severity.toFixed(2)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// ---- Current focus (framework hero + weakest stroke + why) ----

function CurrentFocus({ focus }: { focus: Focus | null }) {
  const hasFocus = focus?.framework || focus?.stroke
  return (
    <div className="mt-5 pt-4" style={{ borderTop: '1px solid var(--line)' }}>
      <div className="eyebrow" style={{ color: 'var(--blue)' }}>Current focus</div>
      {hasFocus ? (
        <div className="mt-2 space-y-3">
          {focus?.framework && (
            <div>
              <div className="text-[15px] font-semibold leading-tight">
                {frameworkLabel(focus.framework.framework)}
              </div>
              <div className="mono text-[11px] mt-0.5" style={{ color: bandColor(focus.framework.band) }}>
                health {Math.round(focus.framework.health)} · {focus.framework.band}
              </div>
            </div>
          )}
          {focus?.stroke && (
            <div>
              <div className="text-[15px] font-semibold leading-tight">
                {dimLabel(focus.stroke.dimension)}
              </div>
              <div className="mono text-[11px] mt-0.5" style={{ color: 'var(--muted)' }}>
                score {focus.stroke.score.toFixed(1)} · weakest stroke
              </div>
              {focus.stroke.top_patterns.length > 0 && (
                <ul className="mt-1.5 space-y-0.5">
                  {focus.stroke.top_patterns.slice(0, 2).map((p, i) => (
                    <li key={i} className="text-xs flex gap-1.5" style={{ color: 'var(--muted)' }}>
                      <span style={{ color: 'var(--faint)' }}>•</span>
                      <span>{p.statement}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>
      ) : (
        <>
          <div className="text-[15px] font-semibold mt-1">No clear focus yet</div>
          <div className="text-xs mt-0.5" style={{ color: 'var(--muted)' }}>
            set once a live weakness emerges across your strokes — keep logging
          </div>
        </>
      )}
    </div>
  )
}

// ---- Dashboard ----

export default function Dashboard(
  { scores, focus, frameworks }: { scores: Scores; focus: Focus | null; frameworks: Framework[] },
) {
  return (
    <section className="space-y-3">
      <div className="eyebrow">Your game at a glance</div>
      <div className="grid gap-4 lg:grid-cols-2">
      <div className="card p-6 rise" style={{ animationDelay: '40ms' }}>
        <div className="flex items-start justify-between">
          <div>
            <AccentBar color="var(--green)" />
            <h2 className="text-[15px] font-bold mt-1.5">Skill Scores</h2>
            <p className="text-xs mt-0.5" style={{ color: 'var(--muted)' }}>stroke dimensions, scored 0–100</p>
          </div>
          <Ring value={scores.overall} size={62} label="overall" />
        </div>
        <Radar dims={scores.dimensions} />
      </div>

      <div className="card p-6 flex flex-col rise" style={{ animationDelay: '120ms' }}>
        <div className="flex items-start justify-between">
          <div>
            <AccentBar color="var(--blue)" />
            <div className="hop mt-1.5">concept → framework</div>
            <h2 className="text-[15px] font-bold">Framework Health</h2>
            <p className="text-xs mt-0.5" style={{ color: 'var(--muted)' }}>concepts rolled up into the pillars of your game</p>
          </div>
          <div className="text-right">
            <div className="eyebrow">Streak</div>
            <div className="mt-1 flex items-baseline gap-1 justify-end">
              <span className="text-2xl font-bold leading-none">{scores.streak}</span>
              <span className="text-xs" style={{ color: 'var(--muted)' }}>wk</span>
            </div>
          </div>
        </div>

        <div className="mt-5 space-y-3.5 flex-1">
          {frameworks.length === 0 ? (
            <p className="text-[13px]" style={{ color: 'var(--faint)' }}>
              No framework signal yet — Rally builds these as concepts emerge across your strokes.
            </p>
          ) : (
            frameworks.map((f) => <FrameworkRow key={f.framework} f={f} />)
          )}
        </div>

        <CurrentFocus focus={focus} />
      </div>
      </div>
    </section>
  )
}
