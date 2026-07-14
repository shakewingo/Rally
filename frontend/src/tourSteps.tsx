import type { ReactNode } from 'react'
import type { Lang } from './types'

export interface TourStep {
  target: string | null   // CSS selector for the highlighted element, or null for a centered step
  title: string
  content: ReactNode
  placement: 'top' | 'bottom' | 'left' | 'right' | 'center'
}

// The 3-tier memory diagram for Step 1 — CSS/flex nodes, no external dependency.
function MemoryDiagram() {
  const node = (label: string, bg: string, key: string) => (
    <span key={key} className="chip" style={{ background: bg, color: '#fff', padding: '3px 8px', borderRadius: 6 }}>
      {label}
    </span>
  )
  const row = (children: ReactNode) => (
    <div style={{ display: 'flex', gap: 6, justifyContent: 'center', flexWrap: 'wrap' }}>{children}</div>
  )
  const arrow = <div style={{ textAlign: 'center', color: 'var(--faint)', fontSize: 14, lineHeight: 1 }}>↓</div>
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 10 }}>
      {row([node('Observation', 'var(--blue)', 'o1'), node('Observation', 'var(--blue)', 'o2'), node('Observation', 'var(--blue)', 'o3')])}
      {arrow}
      {row([node('Pattern', 'var(--amber)', 'p1'), node('Pattern', 'var(--amber)', 'p2')])}
      {arrow}
      {row([node('Concept', 'var(--green)', 'c1')])}
      {arrow}
      {row([node('Briefing', 'var(--ink)', 'b1')])}
    </div>
  )
}

export function getTourSteps(lang: Lang): TourStep[] {
  const zh = lang === 'zh'
  return [
    {
      target: null,
      placement: 'center',
      title: zh ? 'Rally 的三层记忆系统' : "Rally's 3-Tier Memory",
      content: (
        <>
          <p>
            {zh
              ? 'Rally 从你的日志中提取观察 (Observations)，发现重复模式 (Patterns)，归为概念 (Concepts)，最终生成一份简报 (Briefing)。每一层向上抽象，从具体到概括。'
              : 'Rally extracts Observations from your logs, finds repeating Patterns, groups them into Concepts, and finally writes a Briefing. Each tier abstracts upward — from the specific to the general.'}
          </p>
          <MemoryDiagram />
        </>
      ),
    },
    {
      target: '[data-tour="log"]',
      placement: 'bottom',
      title: zh ? '记录训练' : 'Log a Session',
      content: (
        <p>
          {zh
            ? '在这里记录你的任何想法、经历、反思。Rally 会从你的文字或视频中提取关键信息，更新你的记忆系统。'
            : 'Jot down any thought, experience, or reflection here. Rally pulls the key signals from your words or videos and updates your memory.'}
        </p>
      ),
    },
    {
      target: '[data-tour="journal"]',
      placement: 'left',
      title: zh ? '日志 (Journal)' : 'Journal',
      content: (
        <p>
          {zh
            ? '每记录一条 session，Rally 的「快记忆」系统就会立即提取 observation（观察点）——你日志中具体的事实、想法和行动。点击任意 session 查看它的 observations。'
            : "Every session you log feeds Rally's fast memory, which immediately extracts Observations — the concrete facts, thoughts, and actions in your log. Click any session to see its observations."}
        </p>
      ),
    },
    {
      target: '[data-tour="scout-report"]',
      placement: 'right',
      title: zh ? '侦察报告 (Scouting Report)' : 'Scouting Report',
      content: (
        <ul style={{ listStyle: 'disc', paddingLeft: 18, display: 'flex', flexDirection: 'column', gap: 4 }}>
          <li>{zh ? 'Pattern：多个 observation 指向同一主题时，Rally 生成一个 pattern。' : 'Pattern: when several observations point at one theme, Rally forms a pattern.'}</li>
          <li>{zh ? '状态：active（活跃）、resolving（消退中）、resolved（已解决）。' : 'Status: active, resolving, resolved. New finds are active; they fade when they stop appearing.'}</li>
          <li>{zh ? 'Score：综合出现频率、最近性与重要性，越高越显著。' : 'Score: blends frequency, recency, and severity — higher means more prominent.'}</li>
          <li>{zh ? 'Seen X times：这个 pattern 在日志中出现了多少次。' : 'Seen X times: how often this pattern showed up in your logs.'}</li>
          <li>{zh ? 'Concept：Rally 的「慢记忆」系统在积累几轮后，会把相关的活跃 pattern 聚成一个 concept——这是快记忆之外更高层的归纳。' : "Concept: Rally's slow memory kicks in after several rounds, clustering related active patterns into a higher-level concept — the reflective counterpart to the fast memory above."}</li>
        </ul>
      ),
    },
    {
      target: '[data-tour="dashboard"]',
      placement: 'bottom',
      title: zh ? '仪表盘 (Dashboard)' : 'Dashboard',
      content: (
        <p>
          {zh
            ? '左侧「击球评分」是六个维度的分数，用 EWMA（指数加权移动平均）计算，越近的日志权重越高。右侧「框架健康度」展示每个 concept 框架的状态，分数由框架下的 patterns 综合得出。'
            : 'On the left, Stroke Scores rate six dimensions via EWMA (recent logs weigh more). On the right, Framework Health shows each concept framework\'s state, scored from the patterns beneath it.'}
        </p>
      ),
    },
    {
      target: '[data-tour="briefing"]',
      placement: 'bottom',
      title: zh ? '简报 (Briefing)' : 'Briefing',
      content: (
        <p>
          {zh
            ? 'Briefing 是记忆系统的最终输出。它综合当前最活跃的 patterns、维度分数和关注点，用自然语言总结你的状态。可随时刷新生成新的 briefing。'
            : 'The Briefing is the memory system\'s final output — a natural-language summary of your most active patterns, scores, and focus. Refresh it any time.'}
        </p>
      ),
    },
  ]
}
