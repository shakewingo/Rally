// Curated Chinese for Rally's fixed UI chrome (headings, buttons, captions,
// eyebrows). These strings never change, so they're translated once, by hand,
// and seeded into the translation cache — the toggle switches them instantly
// with no network round-trip. Free-form AI prose (briefing/statements/
// observations) is NOT here; it goes through the Qwen-MT translation path.
//
// Keys must match the exact English passed to t() at the call site.

export const UI_ZH: Record<string, string> = {
  // Header / footer
  Feedback: '反馈',
  'Your tennis game, remembered.': '你的网球，被记住。',
  'memory-first coach': '记忆优先的教练',
  'Rally · session 1 gives generic tips · session 8 knows your game':
    'Rally · 第 1 次训练给出通用建议 · 第 8 次训练已了解你的打法',

  // Dashboard
  'At a Glance': '概览',
  'Stroke Scores': '击球评分',
  'six dimensions, scored 0–100': '六个维度，评分 0–100',
  overall: '综合',
  'Framework Health': '框架健康度',
  'how your mechanics hold up across every stroke': '你的技术动作在各种击球中的表现',
  Streak: '连续',
  wk: '周',
  'Rally builds these pillars as it spots patterns across your strokes. Keep logging.':
    'Rally 会在发现你各种击球的模式时逐步构建这些支柱。继续记录。',
  'no concepts yet': '暂无概念',
  'Current focus': '当前重点',
  health: '健康度',
  score: '得分',
  'weakest stroke': '最弱击球',
  'No clear focus yet': '暂无明确重点',
  'Appears once a weakness spans multiple strokes. Keep logging.':
    '当一个弱点跨越多个击球动作时出现。继续记录。',

  // Briefing
  'Before your next session': '下次训练前',
  Briefing: '简报',
  '↻ refresh': '↻ 刷新',
  'writing…': '写作中…',
  'Writing…': '写作中…',
  'Generate briefing': '生成简报',
  'No briefing yet — Rally writes one from your current memory (top patterns, scores, focus). It appears automatically after you log a session, or generate one now.':
    '还没有简报 — Rally 会根据你当前的记忆（热门模式、得分、重点）生成一份。记录训练后会自动出现，或现在就生成一份。',

  // Log a Session
  'Log a Session': '记录训练',
  'Jot down what you worked on. Rally reads between the lines.':
    '记下你练习的内容，Rally 会读懂字里行间。',
  'Text note': '文字记录',
  'Video clip': '视频片段',
  video: '视频',
  'Add log': '添加记录',
  'Rally is reading…': 'Rally 正在阅读…',
  'Rally is watching…': 'Rally 正在观看…',
  'Choose clip': '选择片段',
  'No clip chosen': '未选择片段',
  'Tennis clip · mp4/mov · ≤ 60s · ≤ 100 MB · 480–2560px · Rally samples ~2 frames/sec':
    '网球片段 · mp4/mov · ≤ 60秒 · ≤ 100 MB · 480–2560px · Rally 约每秒采样 2 帧',
  '…or paste a public https://…/clip.mp4 URL': '…或粘贴一个公开的 https://…/clip.mp4 链接',
  'Played 2h with Alex. Backhand slice kept sailing long whenever he pushed me deep. Serve felt great — maybe 6 aces.':
    '和 Alex 打了 2 小时。被压到底线深处时，反手切削总是飘长。发球感觉很好 — 大概 6 个 Ace。',
  'Log anyway': '仍然记录',
  Dismiss: '取消',

  // Scouting Report
  'Scouting Report': '球探报告',
  'what Rally knows about your game': 'Rally 对你打法的了解',
  active: '活跃',
  Active: '活跃',
  resolved: '已解决',
  Resolved: '已解决',
  faded: '已消退',
  Faded: '已消退',
  'See all': '查看全部',
  'See active only': '仅看活跃',
  'No active patterns right now.': '当前没有活跃模式。',
  'Log a few sessions and Rally will start spotting patterns in your game.':
    '记录几次训练，Rally 就会开始发现你打法中的模式。',
  seen: '出现',

  // Journal
  Journal: '训练日志',
  'your notes, and what Rally noticed each time': '你的记录，以及 Rally 每次注意到的',
  entry: '条记录',
  entries: '条记录',
  'No sessions yet — log your first one to start the record.':
    '还没有训练记录 — 记录第一次来开启你的档案。',
  'saved · analysis pending': '已保存 · 分析待处理',
  'what Rally noticed': 'Rally 注意到的',
  situation: '情境',
  outcome: '结果',
  error: '错误',
  'no memory change': '无记忆变化',
  'no error pattern detected': '未发现 error pattern',
  '↻ retry': '↻ 重试',
  'Retry analysis': '重试分析',
  'analyzing…': '分析中…',

  // Delete
  'Delete session': '删除记录',
  '×': '×',
  'Delete this session?': '删除此记录？',
  'Scores will be recalculated. Pattern and concept states may be preserved because state transitions are path-dependent and will self-heal in future sessions.':
    '评分将重新计算。模式和概念状态可能会被保留，因为状态转换是路径依赖且是不可逆的，将在未来训练中自我修复。',
  Cancel: '取消',
  Delete: '删除',
  'Deleting…': '删除中…',

  // Invite gate
  'Rally is in private beta. Enter your invite code to continue.': 'Rally 目前处于内测阶段。请输入邀请码以继续。',
  'That code is not valid or has been used up.': '邀请码无效或已被使用。',
  'Something went wrong. Please try again.': '出了点问题，请重试。',
  Checking: '验证中…',
  'Checking…': '验证中…',
  Enter: '进入',

  // Tour
  Back: '上一步',
  Next: '下一步',
  Done: '完成',
}
