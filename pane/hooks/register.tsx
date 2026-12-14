// dragon-shine-planning-pane: dragon-shine-planning 스킬의 계획 문서를 채팅 옆 패널로 그린다.
//
// 경로·프로젝트 이름은 shine.config.json(없으면 아래 기본값)에서 읽는다 — 다른 프로젝트에서도 그대로 동작.
// 읽는 파일(4초마다, 바뀌었을 때만):
// - 로드맵(기본 docs/ROADMAP.md): 마일스톤 표(| M1 | 상태 | 주제 | `문서` |)와 "## 나중에 할 일" 목록
// - 로드맵 표가 가리키는 마일스톤 문서 전부: "## Phase k — 제목", "완료 조건: ...", "- ✅/🟡/⬜ 항목"
// - 상태 파일(기본 .shine/status.json): 메인 세션이 scripts/shine.py로 쓰는 지금 할 일·확인이 필요한 것·자식 세션
// 패널은 계획 문서를 읽기만 한다. 문서는 메인 세션이 스킬 규칙대로 고친다.
// 쓰는 것은 하나: "확인이 필요해요" 체크박스를 누르면 상태 파일의 그 항목 checked만 바꾼다.

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { ItemState, MilestoneDoc, MilestoneStatus, NeedItem, PlanPhase, PlanView, RoadmapMilestone } from '../types'

const PANE = 'dragon-shine-planning'
const TITLE = '마일스톤'
const COMMAND = 'shine'
const POLL_MS = 4000
const CONFIG_CANDIDATES = ['shine.config.json', 'docs/shine.config.json', 'Docs/shine.config.json']
const DEFAULT_CONFIG = { project: 'My Game', roadmap: 'docs/ROADMAP.md', status: '.shine/status.json' }
const BAR_CELLS = 26
// 패널이 읽는 최근 변화 수(shine.py도 이만큼 보관). 처음엔 CHANGES_SHOWN개만 보이고 눌러서 전부 펼친다.
const MAX_CHANGES = 200
const CHANGES_SHOWN = 5
const HISTORY_KEY = '기록'

const LATER_TAB = 'later'

import type { DecisionEntry } from '../types'

const EMPTY: PlanView = { project: '', milestones: [], activeId: '', docs: {}, later: [], status: null, problems: [] }
const view = atom({ plugin: 'dragon-shine-planning-pane', key: 'view' } as const, EMPTY, { shape: 'plan-4' })
// 사용자가 누른 탭(M1~Mn 또는 나중에 할 일). 빈 문자열이면 진행 중인 마일스톤.
const tab = atom({ plugin: 'dragon-shine-planning-pane', key: 'tab' } as const, '', { shape: 'tab-1' })

// 눌러서 기본 펼침 상태를 뒤집은 칸. 진행 중인 Phase는 기본 펼침, 나머지·결정 기록·지난 기록은 기본 접힘.
const toggled = atom({ plugin: 'dragon-shine-planning-pane', key: 'toggled' } as const, [] as string[], { shape: 'toggled-1' })

let lastStamp = ''
let statusFile = ''

const NEEDS_DONE_KEY = '확인함'

function joinPath(root: string, tail: string): string {
  const sep = root.includes('\\') ? '\\' : '/'

  return root.replace(/[\\/]+$/, '') + sep + tail.replace(/\//g, sep)
}

function parseRoadmap(body: string): { milestones: RoadmapMilestone[]; later: string[] } {
  const milestones: RoadmapMilestone[] = []
  const later: string[] = []
  let inLater = false
  for (const raw of body.split(/\r?\n/)) {
    if (/^##\s/.test(raw)) {
      inLater = /나중에 할 일/.test(raw)
      continue
    }
    if (inLater) {
      const bullet = /^\s*-\s+(.+)$/.exec(raw)
      if (bullet) {
        later.push((bullet[1] ?? '').trim())
      }
      continue
    }
    const row = /^\|\s*(M\d+)\s*\|([^|]*)\|([^|]*)\|([^|]*)\|/.exec(raw)
    if (!row) {
      continue
    }
    const doc = /`(docs\/[^`]+\.md)`/.exec(row[4] ?? '')
    milestones.push({
      id: row[1] ?? '',
      status: (row[2] ?? '').trim(),
      theme: (row[3] ?? '').trim(),
      doc: doc ? (doc[1] ?? '') : '',
    })
  }

  return { milestones, later }
}

function stateOf(mark: string): ItemState {
  if (mark === '✅') {
    return 'done'
  }

  return mark === '🟡' ? 'built' : 'todo'
}

function parseMilestone(body: string): MilestoneDoc {
  const concept = /\*\*한 줄 개념\*\*:\s*(.+)/.exec(body)
  const phases: PlanPhase[] = []
  const decisions: DecisionEntry[] = []
  let current: PlanPhase | undefined
  let inDecisions = false
  for (const raw of body.split(/\r?\n/)) {
    if (/^##\s/.test(raw)) {
      inDecisions = /결정 기록/.test(raw)
    }
    if (inDecisions) {
      const row = /^\|([^|]*)\|([^|]*)\|([^|]*)\|/.exec(raw)
      const date = (row?.[1] ?? '').trim()
      if (row && date && !/^-+$/.test(date) && date !== '날짜') {
        decisions.push({ date, text: (row[2] ?? '').trim(), reason: (row[3] ?? '').trim() })
      }
      continue
    }
    const heading = /^##\s+(Phase\s+.+)$/.exec(raw)
    if (heading) {
      current = { title: (heading[1] ?? '').trim(), goal: '', items: [] }
      phases.push(current)
      continue
    }
    if (/^##\s/.test(raw)) {
      current = undefined
      continue
    }
    if (!current) {
      continue
    }
    const goal = /^완료 조건:\s*(.+)$/.exec(raw)
    if (goal) {
      current.goal = (goal[1] ?? '').trim()
      continue
    }
    const item = /^\s*-\s+(✅|🟡|⬜)\s+(.+)$/u.exec(raw)
    if (item) {
      const [text, why] = (item[2] ?? '').split(/\s+—\s*왜:\s*/u)
      current.items.push({ state: stateOf(item[1] ?? ''), text: (text ?? '').trim(), why: (why ?? '').trim() })
    }
  }

  return { concept: concept ? (concept[1] ?? '').trim() : '', phases, decisions }
}

function parseNeeds(raw: unknown, problems: string[]): NeedItem[] {
  if (!Array.isArray(raw)) {
    return []
  }
  const needs: NeedItem[] = []
  raw.forEach((n: Partial<NeedItem> | null, index) => {
    if (!n || typeof n !== 'object' || typeof n.id !== 'number' || !n.title) {
      problems.push(`needsYou[${index}] 형식이 아닙니다 — shine.py need add로 다시 넣어 주세요.`)
      return
    }
    needs.push({
      id: n.id,
      added: String(n.added ?? ''),
      title: String(n.title),
      how: String(n.how ?? ''),
      detail: String(n.detail ?? ''),
      checked: n.checked === true,
    })
  })

  // 체크 안 한 것이 위, 각각 번호 오름차순
  return needs.sort((a, b) => Number(a.checked) - Number(b.checked) || a.id - b.id)
}

function parseStatus(body: string, problems: string[]): MilestoneStatus | null {
  try {
    const raw = JSON.parse(body) as Partial<MilestoneStatus>

    return {
      updated: String(raw.updated ?? ''),
      now: String(raw.now ?? ''),
      nowWhy: String(raw.nowWhy ?? ''),
      changes: Array.isArray(raw.changes)
        ? raw.changes.slice(0, MAX_CHANGES).map(c => ({ time: String(c?.time ?? ''), text: String(c?.text ?? '') }))
        : [],
      needsYou: parseNeeds(raw.needsYou, problems),
      sessions: Array.isArray(raw.sessions)
        ? raw.sessions.map(s => ({
            name: String(s?.name ?? ''),
            title: String(s?.title ?? ''),
            state: String(s?.state ?? ''),
            summary: String(s?.summary ?? ''),
          }))
        : [],
    }
  } catch {
    return null
  }
}

function pickActive(milestones: RoadmapMilestone[]): RoadmapMilestone | undefined {
  return (
    milestones.find(m => /진행|⏳/.test(m.status)) ?? milestones.find(m => !/완료/.test(m.status)) ?? milestones[0]
  )
}

async function stampOf($: EngineInterface, path: string): Promise<string> {
  const stat = await $.fs.stat(path).catch(() => undefined)

  return stat ? `${stat.mtimeMs}:${stat.size}` : 'none'
}

async function readConfig($: EngineInterface, root: string): Promise<typeof DEFAULT_CONFIG> {
  let body = ''
  for (const candidate of CONFIG_CANDIDATES) {
    body = await $.fs.read(joinPath(root, candidate)).catch(() => '')
    if (body) {
      break
    }
  }
  if (!body) {
    return DEFAULT_CONFIG
  }
  try {
    const raw = JSON.parse(body) as Partial<typeof DEFAULT_CONFIG>

    return {
      project: String(raw.project ?? DEFAULT_CONFIG.project),
      roadmap: String(raw.roadmap ?? DEFAULT_CONFIG.roadmap),
      status: String(raw.status ?? DEFAULT_CONFIG.status),
    }
  } catch {
    return DEFAULT_CONFIG
  }
}

async function load($: EngineInterface): Promise<void> {
  const root = await $.session.cwd()
  const config = await readConfig($, root)
  const roadmapPath = joinPath(root, config.roadmap)
  const statusPath = joinPath(root, config.status)
  statusFile = statusPath
  const roadmapBody = await $.fs.read(roadmapPath).catch(() => '')
  const { milestones, later } = parseRoadmap(roadmapBody)
  const docPaths = milestones.filter(m => m.doc).map(m => joinPath(root, m.doc))
  const stamps = [await stampOf($, roadmapPath), await stampOf($, statusPath)]
  for (const path of docPaths) {
    stamps.push(await stampOf($, path))
  }
  const stamp = stamps.join('|')
  if (stamp === lastStamp) {
    return
  }
  lastStamp = stamp

  const problems: string[] = []
  if (!roadmapBody) {
    problems.push(`${config.roadmap}를 읽지 못했습니다(설정 shine.config.json 확인).`)
  }
  const docs: Record<string, MilestoneDoc> = {}
  for (const m of milestones) {
    if (!m.doc) {
      continue
    }
    const body = await $.fs.read(joinPath(root, m.doc)).catch(() => '')
    if (!body) {
      problems.push(`${m.id} 문서(${m.doc})를 읽지 못했습니다.`)
      continue
    }
    docs[m.id] = parseMilestone(body)
  }
  const statusBody = await $.fs.read(statusPath).catch(() => '')
  const status = statusBody ? parseStatus(statusBody, problems) : null
  if (statusBody && !status) {
    problems.push(`${config.status} 형식이 잘못됐습니다.`)
  }
  await update($, view, () => ({
    project: config.project,
    milestones,
    activeId: pickActive(milestones)?.id ?? '',
    docs,
    later,
    status,
    problems,
  }))
}

function bar(done: number, built: number, total: number): string {
  if (total === 0) {
    return '░'.repeat(BAR_CELLS)
  }
  const doneCells = Math.round((done / total) * BAR_CELLS)
  const builtCells = Math.min(BAR_CELLS - doneCells, Math.round((built / total) * BAR_CELLS))

  return '█'.repeat(doneCells) + '▓'.repeat(builtCells) + '░'.repeat(BAR_CELLS - doneCells - builtCells)
}

function count(phase: PlanPhase, state: ItemState): number {
  return phase.items.filter(item => item.state === state).length
}

function milestoneMark(status: string): string {
  if (/완료/.test(status)) {
    return '✅'
  }
  if (/⏳/.test(status)) {
    return '⏳'
  }

  return /진행/.test(status) ? '●' : '○'
}

function sessionMark(state: string): string {
  if (/needs|대기|input/i.test(state)) {
    return '⚠️'
  }
  if (/work|진행|running/i.test(state)) {
    return '⏳'
  }

  return /fail|실패/i.test(state) ? '❌' : '💤'
}

const ITEM_MARK: Record<ItemState, string> = { done: '✅', built: '🟡', todo: '⬜' }

// 체크박스: 상태 파일을 다시 읽어 그 번호의 checked만 바꿔 쓴다(다른 칸은 shine.py가 쓴 그대로).
async function setChecked($: EngineInterface, id: number, checked: boolean): Promise<void> {
  if (!statusFile) {
    return
  }
  const raw = JSON.parse(await $.fs.read(statusFile)) as { needsYou?: Array<Partial<NeedItem>> }
  const need = (raw.needsYou ?? []).find(n => n?.id === id)
  if (!need) {
    return
  }
  need.checked = checked
  await $.fs.write(statusFile, JSON.stringify(raw, null, 2) + '\n')
  lastStamp = ''
  await load($)
}

async function openPane($: EngineInterface) {
  return $.ui.open({ id: PANE, title: TITLE })
}

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: COMMAND, description: '마일스톤·Phase·자식 세션 패널 열기' })
    await $.tool.register({
      name: 'open_pane',
      description: '마일스톤 패널(dragon-shine-planning)을 채팅 옆 오른쪽에 연다. 사용자가 패널·사이드바에 계획이 안 보인다고 할 때 쓴다.',
      isReadOnly: true,
      isDeferred: false,
    })
    lastStamp = ''
    await load($).catch(() => undefined)
    $.clock.every(POLL_MS, () => void load($).catch(() => undefined))
    void openPane($)

    return next(e)
  })

  on('command.run', { command: COMMAND }, async $ => {
    lastStamp = ''
    await load($).catch(() => undefined)
    await openPane($)

    return { text: '마일스톤 패널을 열었습니다.' }
  })

  on('tool.run', { tool: 'mcp__dragon-shine-planning-pane__open_pane' }, async $ => {
    lastStamp = ''
    await load($).catch(() => undefined)
    const placed = await openPane($)

    return { result: placed.isPlaced ? '마일스톤 패널을 열었습니다.' : '패널을 열었지만 지금 화면에 자리가 없습니다. 창을 넓히거나 /shine을 입력해 주세요.' }
  })

  on('ui.render', { component: 'Pane', requestId: PANE }, async ($, e) => {
    const { Box, Button, Text } = $.ui.resolve(e)
    const v = await read($, view)
    const picked = await read($, tab)
    const selectedId = picked || v.activeId
    const status = v.status
    const waiting = (status?.sessions ?? []).filter(s => /needs|대기|input/i.test(s.state))
    const needs = status?.needsYou ?? []
    const pick = (id: string) => void update($, tab, () => id)
    const flipped = await read($, toggled)
    const flip = (key: string) =>
      void update($, toggled, keys => (keys.includes(key) ? keys.filter(k => k !== key) : [...keys, key]))
    const changes = status?.changes ?? []
    const historyOpen = flipped.includes(HISTORY_KEY)
    const shownChanges = historyOpen ? changes : changes.slice(0, CHANGES_SHOWN)

    const tabs = (
      <Box flexDirection="row" gap={1} flexWrap="wrap">
        {v.milestones.map(m => (
          <Button key={`tab-${m.id}`} onPress={() => pick(m.id)}>
            <Text bold={m.id === selectedId} underline={m.id === selectedId}>
              {milestoneMark(m.status)} {m.id}
            </Text>{' '}
            <Text dimColor>{m.status.replace(/^[▶⏳✅]\s*/u, '')}</Text>
          </Button>
        ))}
        <Button key="tab-later" onPress={() => pick(LATER_TAB)}>
          <Text bold={selectedId === LATER_TAB} underline={selectedId === LATER_TAB}>
            ○ 나중에 할 일
          </Text>{' '}
          <Text dimColor>{v.later.length}</Text>
        </Button>
      </Box>
    )

    return (
      <Box flexDirection="column" gap={1}>
        <Box flexDirection="column">
          <Text bold>🐉 {v.project || '마일스톤'}</Text>
          {tabs}
          {status?.updated ? <Text dimColor>갱신 {status.updated}</Text> : null}
          {v.problems.map(problem => (
            <Text color="red">{problem}</Text>
          ))}
        </Box>

        {status?.now ? (
          <Box flexDirection="column" borderStyle="round" paddingX={1}>
            <Text dimColor>지금 할 일</Text>
            <Text>{status.now}</Text>
            {status.nowWhy ? <Text dimColor>왜: {status.nowWhy}</Text> : null}
          </Box>
        ) : null}

        {needs.length > 0 || waiting.length > 0
          ? renderNeeds(Box, Button, Text, needs, waiting.map(s => s.title), flipped, flip, (id, checked) =>
              void setChecked($, id, checked).catch(() => undefined),
            )
          : null}

        {selectedId === LATER_TAB
          ? renderLater(Box, Text, v)
          : renderMilestone(Box, Button, Text, v, selectedId, flipped, flip)}

        {changes.length > 0 ? (
          <Box flexDirection="column">
            <Text bold>최근 변화</Text>
            {shownChanges.map(c => (
              <Text>
                <Text dimColor>{c.time}</Text> {c.text}
              </Text>
            ))}
            {changes.length > CHANGES_SHOWN ? (
              <Button key="history" onPress={() => flip(HISTORY_KEY)}>
                <Text color="cyan">
                  {historyOpen ? '▲ 접기' : `▼ 지난 기록 전체 보기 (${changes.length - CHANGES_SHOWN}개 더)`}
                </Text>
              </Button>
            ) : null}
          </Box>
        ) : null}

        <Box flexDirection="column">
          <Text bold>자식 세션</Text>
          {(status?.sessions ?? []).length === 0 ? <Text dimColor>없음</Text> : null}
          {(status?.sessions ?? []).map(s => (
            <Box flexDirection="column">
              <Text>
                {sessionMark(s.state)} {s.title} <Text dimColor>({s.state})</Text>
              </Text>
              {s.summary ? <Text dimColor>   {s.summary}</Text> : null}
            </Box>
          ))}
        </Box>
      </Box>
    )
  })
}

type Elements = ReturnType<EngineInterface['ui']['resolve']>

// 한 항목 = 체크박스 줄(☐ #번호 요약 · 날짜) + 확인 방법 한 줄 + 접힌 자세히. 체크한 것은 아래 칸에 흐리게, 기본 접힘.
function renderNeeds(
  Box: Elements['Box'],
  Button: Elements['Button'],
  Text: Elements['Text'],
  needs: NeedItem[],
  waiting: string[],
  flipped: string[],
  flip: (key: string) => void,
  check: (id: number, checked: boolean) => void,
) {
  const open = needs.filter(n => !n.checked)
  const done = needs.filter(n => n.checked)
  const doneOpen = flipped.includes(NEEDS_DONE_KEY)
  const row = (n: NeedItem) => {
    const key = `need/${n.id}`
    const detailOpen = flipped.includes(key)

    return (
      <Box flexDirection="column">
        <Button key={`check-${n.id}`} onPress={() => check(n.id, !n.checked)}>
          <Text dimColor={n.checked} strikethrough={n.checked}>
            {n.checked ? '☑' : '☐'} <Text bold={!n.checked}>#{n.id}</Text> {n.title}
          </Text>{' '}
          <Text dimColor>{n.added.slice(5)}</Text>
        </Button>
        {n.how && !n.checked ? <Text color="yellow">{'    '}확인: {n.how}</Text> : null}
        {n.detail && !n.checked ? (
          <Button key={`detail-${n.id}`} onPress={() => flip(key)}>
            <Text dimColor>
              {'    '}
              {detailOpen ? '▼ 접기' : '▶ 자세히'}
            </Text>
          </Button>
        ) : null}
        {n.detail && detailOpen && !n.checked ? <Text dimColor>{'      '}{n.detail}</Text> : null}
      </Box>
    )
  }

  return (
    <Box flexDirection="column">
      <Text bold>
        확인이 필요해요 <Text dimColor>남음 {open.length} · 확인함 {done.length} — ☐를 눌러 체크</Text>
      </Text>
      {open.map(row)}
      {waiting.map(title => (
        <Text color="yellow">⚠️ {title}: 세션에서 답을 기다립니다</Text>
      ))}
      {done.length > 0 ? (
        <Button key="needs-done" onPress={() => flip(NEEDS_DONE_KEY)}>
          <Text dimColor>
            {doneOpen ? '▼' : '▶'} 확인한 것 {done.length}
          </Text>
        </Button>
      ) : null}
      {doneOpen ? done.map(row) : null}
    </Box>
  )
}

function renderLater(Box: Elements['Box'], Text: Elements['Text'], v: PlanView) {
  return (
    <Box flexDirection="column">
      <Text bold>나중에 할 일 ({v.later.length})</Text>
      <Text dimColor>이번 마일스톤 밖의 일. 시기가 정해지면 해당 마일스톤으로 옮깁니다.</Text>
      {v.later.map(line => (
        <Text>○ {line}</Text>
      ))}
    </Box>
  )
}

function renderMilestone(
  Box: Elements['Box'],
  Button: Elements['Button'],
  Text: Elements['Text'],
  v: PlanView,
  id: string,
  flipped: string[],
  flip: (key: string) => void,
) {
  const milestone = v.milestones.find(m => m.id === id)
  if (!milestone) {
    return <Text dimColor>로드맵에 마일스톤이 없습니다.</Text>
  }
  const doc = v.docs[id]
  const phases = doc?.phases ?? []
  const all = phases.flatMap(phase => phase.items)
  const doneAll = all.filter(item => item.state === 'done').length
  const builtAll = all.filter(item => item.state === 'built').length
  const current = phases.find(phase => phase.items.some(item => item.state !== 'done'))

  return (
    <Box flexDirection="column" gap={1}>
      <Box flexDirection="column">
        <Text bold>
          {milestone.id} · {milestone.status}
        </Text>
        <Text>{milestone.theme}</Text>
        {doc?.concept ? <Text dimColor>한 줄 개념: {doc.concept}</Text> : null}
        {!doc ? <Text dimColor>아직 계획 문서가 없습니다. 앞 마일스톤이 끝나면 작성합니다.</Text> : null}
      </Box>

      {all.length > 0 ? (
        <Box flexDirection="column">
          <Text>
            {bar(doneAll, builtAll, all.length)} {doneAll}/{all.length}
          </Text>
          <Text dimColor>
            ✅ 검증 {doneAll} · 🟡 구현 {builtAll} · ⬜ 남음 {all.length - doneAll - builtAll}
          </Text>
        </Box>
      ) : null}

      {phases.map(phase => {
        const done = count(phase, 'done')
        const built = count(phase, 'built')
        const isDone = done === phase.items.length && phase.items.length > 0
        const isCurrent = phase === current
        const key = `${id}/${phase.title}`
        // 진행 중인 Phase만 기본으로 펼친다. 누르면 뒤집힌다(완료된 Phase도 눌러서 무엇을 했는지 본다).
        const isOpen = isCurrent !== flipped.includes(key)

        return (
          <Box flexDirection="column">
            <Button key={`phase-${key}`} onPress={() => flip(key)}>
              <Text bold={isCurrent} dimColor={isDone && !isOpen}>
                {isOpen ? '▼' : '▶'} {isDone ? '✅' : isCurrent ? '●' : '○'} {phase.title.replace(/\s*✅$/u, '')}{' '}
                {done}/{phase.items.length}
                {built > 0 ? ` (🟡${built})` : ''}
              </Text>
            </Button>
            {isOpen && phase.goal ? <Text dimColor>   완료 조건: {phase.goal}</Text> : null}
            {isOpen
              ? phase.items.map(item => (
                  <Box flexDirection="column">
                    <Text dimColor={item.state === 'done'}>
                      {'   '}
                      {ITEM_MARK[item.state]} {item.text}
                    </Text>
                    {item.why ? (
                      <Text color={item.state === 'built' ? 'yellow' : undefined} dimColor={item.state !== 'built'}>
                        {'      '}왜: {item.why}
                      </Text>
                    ) : null}
                  </Box>
                ))
              : null}
          </Box>
        )
      })}

      {(doc?.decisions ?? []).length > 0 ? renderDecisions(Box, Button, Text, id, doc?.decisions ?? [], flipped, flip) : null}
    </Box>
  )
}

function renderDecisions(
  Box: Elements['Box'],
  Button: Elements['Button'],
  Text: Elements['Text'],
  id: string,
  decisions: DecisionEntry[],
  flipped: string[],
  flip: (key: string) => void,
) {
  const key = `${id}/결정`
  const isOpen = flipped.includes(key)

  return (
    <Box flexDirection="column">
      <Button key={`decisions-${key}`} onPress={() => flip(key)}>
        <Text bold>
          {isOpen ? '▼' : '▶'} 결정 기록 {decisions.length}
        </Text>
      </Button>
      {isOpen
        ? decisions.map(d => (
            <Box flexDirection="column">
              <Text>
                {'   '}
                <Text dimColor>{d.date}</Text> {d.text}
              </Text>
              {d.reason ? <Text dimColor>{'      '}{d.reason}</Text> : null}
            </Box>
          ))
        : null}
    </Box>
  )
}
