// dragon-shine-planning-pane: dragon-shine-planning 스킬의 계획 문서를 채팅 옆 패널로 그린다.
//
// 경로·프로젝트 이름은 shine.config.json(없으면 아래 기본값)에서 읽는다 — 다른 프로젝트에서도 그대로 동작.
// 읽는 파일(4초마다, 바뀌었을 때만):
// - 로드맵(기본 docs/ROADMAP.md): 마일스톤 표(| M1 | 상태 | 주제 | `문서` |)와 "## 나중에 할 일" 목록
// - 로드맵 표가 가리키는 마일스톤 문서 전부: "## Phase k — 제목", "완료 조건: ...", "- ✅/🟡/⬜ 항목"
// - 상태 파일(기본 .shine/status.json): scripts/shine.py로 쓰는 지금 할 일·최근 변화·자식 세션
// - 현황판(.shine/board.json): 진행 중인 마일스톤의 할 일. 대장들이 shine.py board로 고친다(문서의 Phase 대신 이것을 그린다)
// 패널은 위 파일을 읽기만 한다. 쓰는 것은 하나: 사용자가 누른 확인 표시(.shine/board-checks.json, 패널만 쓴다).

import { atom, read, update } from 'claude-code'
import type { EngineInterface, Register } from 'claude-code'

import type { Board, BoardChecks, BoardItem, BoardStep, DecisionEntry, ItemState, MilestoneDoc, MilestoneStatus, PlanPhase, PlanView, RoadmapMilestone } from '../types'

const PANE = 'dragon-shine-planning'
const TITLE = '마일스톤'
const COMMAND = 'shine'
const POLL_MS = 4000
const CONFIG_CANDIDATES = ['shine.config.json', 'docs/shine.config.json', 'Docs/shine.config.json']
const DEFAULT_CONFIG = { project: 'My Game', roadmap: 'docs/ROADMAP.md', status: '.shine/status.json' }
const BOARD_FILE = '.shine/board.json'
const CHECKS_FILE = '.shine/board-checks.json'
const BAR_CELLS = 26
const AREA_BAR_CELLS = 12
// 패널이 읽는 최근 변화 수(shine.py도 이만큼 보관). 처음엔 CHANGES_SHOWN개만 보이고 눌러서 전부 펼친다.
const MAX_CHANGES = 200
const CHANGES_SHOWN = 5
const HISTORY_KEY = '기록'

const LATER_TAB = 'later'

const EMPTY: PlanView = { project: '', milestones: [], activeId: '', docs: {}, later: [], status: null, board: null, checks: {}, problems: [] }
const view = atom({ plugin: 'dragon-shine-planning-pane', key: 'view' } as const, EMPTY, { shape: 'plan-5' })
// 사용자가 누른 탭(M1~Mn 또는 나중에 할 일). 빈 문자열이면 진행 중인 마일스톤.
const tab = atom({ plugin: 'dragon-shine-planning-pane', key: 'tab' } as const, '', { shape: 'tab-1' })

// 눌러서 기본 펼침 상태를 뒤집은 칸. 진행 중인 Phase는 기본 펼침, 나머지·결정 기록·지난 기록은 기본 접힘.
const toggled = atom({ plugin: 'dragon-shine-planning-pane', key: 'toggled' } as const, [] as string[], { shape: 'toggled-1' })

let lastStamp = ''
let rootDir = ''

// 항목의 그림·html. 경로는 see·detail 글과 files 칸에서 찾는다(상대 경로는 프로젝트 기준).
const FILE_PATTERN = /(?:[A-Za-z]:[\\/])?[\w.\-\\/가-힣]+\.(?:png|jpe?g|gif|html?)(?:#[\w\-]+)?/giu
// 한 그림(펼친 칸 전체 합도) 상한. Image는 한 화면에 2 MiB까지라 그보다 작게 잡는다.
const PICTURE_BUDGET = 1_800_000
const PICTURE_COLUMNS = 44
const PICTURE_ROWS = 22
type Picture = { stamp: string; base64: string; size: number } | { stamp: string; base64: ''; size: number; error: string }
const pictures = new Map<string, Picture>()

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

function parseBoard(body: string): Board | null {
  try {
    const raw = JSON.parse(body) as Board

    return Array.isArray(raw.items) && Array.isArray(raw.areas) ? raw : null
  } catch {
    return null
  }
}

function parseStatus(body: string): MilestoneStatus | null {
  try {
    const raw = JSON.parse(body) as Partial<MilestoneStatus>

    return {
      updated: String(raw.updated ?? ''),
      now: String(raw.now ?? ''),
      nowWhy: String(raw.nowWhy ?? ''),
      changes: Array.isArray(raw.changes)
        ? raw.changes.slice(0, MAX_CHANGES).map(c => ({ time: String(c?.time ?? ''), text: String(c?.text ?? '') }))
        : [],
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

// 세션 작업 폴더는 cd·워크트리 진입으로 자주 바뀐다(하위 폴더, .claude/worktrees/<이름>).
// 그대로 쓰면 로드맵·상태 파일을 못 읽어 마일스톤·현황판이 사라진다. 그래서 프로젝트 뿌리를 찾는다:
// 워크트리면 그 앞 폴더(상태 파일은 git 밖이라 뿌리에만 있다), 그다음 설정 파일이 있는 위쪽 폴더.
const WORKTREE_MARK = /[\\/]\.claude[\\/]worktrees[\\/].*$/
const MAX_PARENT_STEPS = 8

function parentOf(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, '')
  const cut = Math.max(trimmed.lastIndexOf('\\'), trimmed.lastIndexOf('/'))

  return cut > 0 ? trimmed.slice(0, cut) : trimmed
}

async function findRoot($: EngineInterface, cwd: string): Promise<string> {
  let dir = cwd.replace(WORKTREE_MARK, '')
  for (let step = 0; step < MAX_PARENT_STEPS; step++) {
    for (const candidate of CONFIG_CANDIDATES) {
      const found = await $.fs.stat(joinPath(dir, candidate)).catch(() => undefined)
      if (found) {
        return dir
      }
    }
    const up = parentOf(dir)
    if (up === dir) {
      break
    }
    dir = up
  }

  return cwd.replace(WORKTREE_MARK, '')
}

async function load($: EngineInterface): Promise<void> {
  const root = await findRoot($, await $.session.cwd())
  const config = await readConfig($, root)
  const roadmapPath = joinPath(root, config.roadmap)
  const statusPath = joinPath(root, config.status)
  rootDir = root
  const roadmapBody = await $.fs.read(roadmapPath).catch(() => '')
  const { milestones, later } = parseRoadmap(roadmapBody)
  const docPaths = milestones.filter(m => m.doc).map(m => joinPath(root, m.doc))
  const stamps: string[] = []
  for (const path of [roadmapPath, statusPath, joinPath(root, BOARD_FILE), joinPath(root, CHECKS_FILE)]) {
    stamps.push(await stampOf($, path))
  }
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
  const status = statusBody ? parseStatus(statusBody) : null
  if (statusBody && !status) {
    problems.push(`${config.status} 형식이 잘못됐습니다.`)
  }
  const boardBody = await $.fs.read(joinPath(root, BOARD_FILE)).catch(() => '')
  const board = boardBody ? parseBoard(boardBody) : null
  if (boardBody && !board) {
    problems.push(`${BOARD_FILE} 형식이 잘못됐습니다.`)
  }
  const checks = await readChecks($)
  await update($, view, () => ({
    project: config.project,
    milestones,
    activeId: (milestones.find(m => m.id === board?.milestone) ?? pickActive(milestones))?.id ?? '', // 앞 마일스톤이 ⏳ 대기로 남아 있어도 현황판부터
    docs,
    later,
    status,
    board,
    checks,
    problems,
  }))
}

function bar(done: number, built: number, total: number, cells = BAR_CELLS): string {
  if (total === 0) {
    return '░'.repeat(cells)
  }
  const doneCells = Math.round((done / total) * cells)
  const builtCells = Math.min(cells - doneCells, Math.round((built / total) * cells))

  return '█'.repeat(doneCells) + '▓'.repeat(builtCells) + '░'.repeat(cells - doneCells - builtCells)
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

const isWaiting = (state: string) => /needs|대기|input/i.test(state)

function sessionMark(state: string): string {
  if (isWaiting(state)) {
    return '⚠️'
  }
  if (/work|진행|running/i.test(state)) {
    return '⏳'
  }

  return /fail|실패/i.test(state) ? '❌' : '💤'
}

const ITEM_MARK: Record<ItemState, string> = { done: '✅', built: '🟡', todo: '⬜' }

function filesOf(n: BoardItem): string[] {
  const found = [...n.files, ...`${n.see}\n${n.detail}`.matchAll(FILE_PATTERN)].map(m => (typeof m === 'string' ? m : m[0]))

  return [...new Set(found.map(f => f.trim()))]
}

function absolute(path: string): string {
  const bare = path.replace(/#.*$/, '')

  return /^([A-Za-z]:[\\/]|[\\/])/.test(bare) ? bare : joinPath(rootDir, bare)
}

function fileUrl(path: string): string {
  const anchor = /#.*$/.exec(path)?.[0] ?? ''

  return 'file:///' + encodeURI(absolute(path).replace(/\\/g, '/').replace(/^\/+/, '')) + anchor
}

const isPicture = (path: string) => /\.(png)$/i.test(path.replace(/#.*$/, ''))

// 펼친 항목의 png만 읽는다. 바뀌지 않았으면 다시 읽지 않는다.
async function loadPicture($: EngineInterface, path: string): Promise<Picture> {
  const full = absolute(path)
  const stat = await $.fs.stat(full).catch(() => undefined)
  if (!stat) {
    return { stamp: 'none', base64: '', size: 0, error: '파일 없음' }
  }
  const stamp = `${stat.mtimeMs}:${stat.size}`
  const cached = pictures.get(full)
  if (cached && cached.stamp === stamp) {
    return cached
  }
  const picture: Picture =
    stat.size > PICTURE_BUDGET
      ? { stamp, base64: '', size: stat.size, error: `그림이 커서(${Math.round(stat.size / 1024)}KB) 여기서 못 보임` }
      : { stamp, base64: ((await $.fs.read(full, { as: 'bytes' })) as { base64: string }).base64, size: stat.size }
  pictures.set(full, picture)

  return picture
}

async function readChecks($: EngineInterface): Promise<BoardChecks> {
  const body = await $.fs.read(joinPath(rootDir, CHECKS_FILE)).catch(() => '')
  try {
    return body ? (JSON.parse(body) as BoardChecks) : {}
  } catch {
    return {}
  }
}

const isChecked = (item: BoardItem, checks: BoardChecks) => item.see !== '' && checks[String(item.id)] === item.asked

async function flipChecked($: EngineInterface, item: BoardItem): Promise<void> {
  const checks = await readChecks($)
  const { [String(item.id)]: before, ...rest } = checks
  const next = before === item.asked ? rest : { ...rest, [String(item.id)]: item.asked }
  await $.fs.write(joinPath(rootDir, CHECKS_FILE), JSON.stringify(next, null, 1) + '\n')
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
    const elements = $.ui.resolve(e)
    const { Box, Button, Text } = elements
    const v = await read($, view)
    const picked = await read($, tab)
    const selectedId = picked || v.activeId
    const status = v.status
    const flipped = await read($, toggled)
    const board = v.board && v.board.milestone === selectedId ? v.board : null
    const shown: Record<string, Picture> = {}
    for (const open of (board?.items ?? []).filter(item => flipped.includes(itemKey(item)))) {
      for (const path of filesOf(open).filter(isPicture)) {
        shown[path] = await loadPicture($, path).catch(() => ({ stamp: '', base64: '' as const, size: 0, error: '읽기 실패' }))
      }
    }
    const pick = (id: string) => void update($, tab, () => id)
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

        {selectedId === LATER_TAB
          ? renderLater(Box, Text, v)
          : renderMilestone(elements, v, selectedId, flipped, flip, board
              ? renderBoard(elements, board, v.checks, shown, flipped, flip, item => void flipChecked($, item).catch(() => undefined))
              : null)}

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
                {isWaiting(s.state) ? <Text color="yellow"> 답을 기다립니다</Text> : null}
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

const STEP_MARK: Record<BoardStep, string> = { '할 일': '○', '만드는 중': '◔', '시험 통과': '◑', '합쳐짐': '◕', '끝남': '✅' }
const STEP_COLOR: Record<BoardStep, string | undefined> = { '할 일': undefined, '만드는 중': 'yellow', '시험 통과': 'cyan', '합쳐짐': 'blue', '끝남': 'green' }
const STEPS = Object.keys(STEP_MARK) as BoardStep[]
const DROPPED_KEY = 'board/뺀 항목'
const STAGE_DONE = '끝남'

const itemKey = (item: BoardItem) => `item/${item.id}`
const inStep = (items: BoardItem[], step: BoardStep) => items.filter(item => item.step === step).length

type BoardDraw = {
  elements: Elements
  checks: BoardChecks
  shown: Record<string, Picture>
  flipped: string[]
  flip: (key: string) => void
  check: (item: BoardItem) => void
  budget: number
}

// 대분류(접기·막대·끝난 수) → 중분류 → 소분류 한 줄. 사용자가 볼 것은 그 분류 맨 위에 두고, 접혀 있어도 보인다.
function renderBoard(
  elements: Elements,
  board: Board,
  checks: BoardChecks,
  shown: Record<string, Picture>,
  flipped: string[],
  flip: (key: string) => void,
  check: (item: BoardItem) => void,
) {
  const { Box, Button, Text } = elements
  const draw: BoardDraw = { elements, checks, shown, flipped, flip, check, budget: PICTURE_BUDGET }
  const owners = new Map(board.areas.map(a => [a.area, a.owner]))
  const areas = [...new Set([...board.areas.map(a => a.area), ...board.items.map(i => i.area)])]
  const toSee = board.items.filter(i => i.see && !isChecked(i, checks)).length
  const droppedOpen = flipped.includes(DROPPED_KEY)

  return (
    <Box flexDirection="column" gap={1}>
      <Box flexDirection="column">
        <Text>
          {bar(inStep(board.items, '끝남'), inStep(board.items, '합쳐짐'), board.items.length)}{' '}
          <Text bold>
            끝남 {inStep(board.items, '끝남')}/{board.items.length}
          </Text>
        </Text>
        <Box flexDirection="row" gap={1} flexWrap="wrap">
          {STEPS.map(step => (
            <Text color={STEP_COLOR[step]}>
              {STEP_MARK[step]} {step} {inStep(board.items, step)}
            </Text>
          ))}
        </Box>
        {toSee > 0 ? <Text color="yellow">👀 직접 보실 것 {toSee}개 — 각 분류 맨 위에 있습니다</Text> : null}
        <Text dimColor>갱신 {board.updated}</Text>
      </Box>

      {board.stages.length > 0 ? renderStages(elements, board) : null}

      {areas.map(area => {
        const items = board.items.filter(i => i.area === area)

        return items.length > 0 ? renderArea(draw, area, owners.get(area) ?? '', items) : null
      })}

      {board.dropped.length > 0 ? (
        <Box flexDirection="column">
          <Button key="dropped" onPress={() => flip(DROPPED_KEY)}>
            <Text dimColor>
              {droppedOpen ? '▼' : '▶'} 뺀 항목 {board.dropped.length}
            </Text>
          </Button>
          {droppedOpen
            ? board.dropped.map(d => (
                <Text dimColor>
                  {'  '}
                  {d.area} · {d.title} — {d.reason} ({d.droppedAt.slice(5, 10)})
                </Text>
              ))
            : null}
        </Box>
      ) : null}
    </Box>
  )
}

function renderStages({ Box, Text }: Elements, board: Board) {
  const here = board.stages.find(s => s.step !== STAGE_DONE)

  return (
    <Box flexDirection="column">
      <Text bold>중간 단계</Text>
      {board.stages.map(stage => {
        const feedback = board.items.filter(i => i.feedback === stage.name)
        const isHere = stage === here

        return (
          <Text dimColor={!isHere}>
            {stage.step === STAGE_DONE ? '✅' : isHere ? '▶' : '○'} <Text bold={isHere}>{stage.name}</Text>
            {isHere ? <Text color="cyan"> {stage.step}</Text> : null}
            {stage.goal ? ` — ${stage.goal}` : ''}
            {feedback.length > 0 ? <Text color="magenta"> 💬 피드백 {inStep(feedback, '끝남')}/{feedback.length}</Text> : null}
          </Text>
        )
      })}
    </Box>
  )
}

function renderArea(draw: BoardDraw, area: string, owner: string, items: BoardItem[]) {
  const { Box, Button, Text } = draw.elements
  const key = `board/${area}`
  const isOpen = draw.flipped.includes(key)
  const done = inStep(items, '끝남')
  const needsUser = (item: BoardItem) => item.see !== '' && !isChecked(item, draw.checks)
  const first = items.filter(needsUser)
  const blocked = items.filter(i => i.blocked).length
  const rest = items.filter(i => !needsUser(i))
  const groups = [...new Set(rest.map(i => i.group))]

  return (
    <Box flexDirection="column">
      <Button key={`area-${area}`} onPress={() => draw.flip(key)}>
        <Text bold>
          {isOpen ? '▼' : '▶'} {area}
        </Text>{' '}
        <Text>
          {bar(done, inStep(items, '합쳐짐'), items.length, AREA_BAR_CELLS)} {done}/{items.length}
        </Text>
        {blocked > 0 ? <Text color="red"> ⛔{blocked}</Text> : null}
      </Button>
      {isOpen && owner ? <Text dimColor>{'  '}담당 {owner}</Text> : null}
      {first.map(item => renderItem(draw, item, true))}
      {isOpen
        ? groups.map(group => {
            const mine = rest.filter(i => i.group === group)

            return (
              <Box flexDirection="column">
                <Text>
                  {'  '}
                  <Text underline>{group}</Text>{' '}
                  <Text dimColor>
                    {inStep(mine, '끝남')}/{mine.length}
                  </Text>
                </Text>
                {mine.map(item => renderItem(draw, item, false))}
              </Box>
            )
          })
        : null}
    </Box>
  )
}

// 소분류 한 줄. 누르면 설명·그림·html 열기가 나온다. withGroup: 맨 위로 올라온 줄에는 중분류 이름을 같이 쓴다.
function renderItem(draw: BoardDraw, item: BoardItem, withGroup: boolean) {
  const { Box, Button, Markdown, Text } = draw.elements
  const isOpen = draw.flipped.includes(itemKey(item))
  const files = filesOf(item)
  const checked = isChecked(item, draw.checks)

  return (
    <Box flexDirection="column" paddingLeft={2}>
      <Button key={`item-${item.id}`} onPress={() => draw.flip(itemKey(item))}>
        <Text dimColor={item.step === '끝남'}>
          {withGroup ? '👀' : <Text color={STEP_COLOR[item.step]}>{STEP_MARK[item.step]}</Text>} {withGroup ? `${item.group} › ` : ''}
          {item.title}
        </Text>
        <Text color={STEP_COLOR[item.step]} dimColor={item.step === '할 일'}>
          {' '}
          {item.step}
        </Text>
        {item.feedback ? <Text color="magenta"> 💬 {item.feedback}</Text> : null}
      </Button>
      {item.blocked ? <Text color="red">{'   '}⛔ 막힘: {item.blocked}</Text> : null}
      {item.see && (withGroup || isOpen) ? (
        <Box flexDirection="column" paddingLeft={3}>
          <Text color="yellow">{item.see}</Text>
          <Button key={`check-${item.id}`} onPress={() => draw.check(item)}>
            <Text>{checked ? '☑ 확인함(누르면 해제)' : '☐ 봤으면 누르기'}</Text>
          </Button>
        </Box>
      ) : null}
      {isOpen ? (
        <Box flexDirection="column" paddingLeft={3}>
          <Text dimColor>
            #{item.id}
            {item.owner ? ` · 담당 ${item.owner}` : ''}
            {item.branch ? ` · 분기 ${item.branch}` : ''}
          </Text>
          {item.approved ? <Text dimColor>승인: {item.approved}</Text> : null}
          {item.detail ? <Markdown key={`md-${item.id}`} text={item.detail} /> : null}
          {files.map(path => renderFile(draw, path))}
        </Box>
      ) : null}
    </Box>
  )
}

function renderFile(draw: BoardDraw, path: string) {
  const { Box, Image, Link, Text } = draw.elements
  const name = path.replace(/^.*[\\/]/, '')
  if (!isPicture(path)) {
    return (
      <Text>
        🌐 <Link href={fileUrl(path)}>{name} 열기</Link>
      </Text>
    )
  }
  const picture = draw.shown[path]
  const fits = Boolean(picture?.base64) && (picture?.size ?? 0) <= draw.budget
  const why = picture && 'error' in picture ? picture.error : '한 번에 보일 그림이 많아 생략'
  if (fits) {
    draw.budget -= picture?.size ?? 0
  }

  return (
    <Box flexDirection="column">
      {fits ? (
        <Image source={{ png: picture?.base64 ?? '' }} columns={PICTURE_COLUMNS} rows={PICTURE_ROWS} alt={name} />
      ) : (
        <Text dimColor>🖼 {why}</Text>
      )}
      <Text dimColor>
        <Link href={fileUrl(path)}>{name} 원본 열기</Link>
      </Text>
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

// board: 이 마일스톤의 현황판을 그린 것. 있으면 문서의 Phase 대신 보인다(할 일의 원본은 하나).
function renderMilestone(
  elements: Elements,
  v: PlanView,
  id: string,
  flipped: string[],
  flip: (key: string) => void,
  board: ReturnType<typeof renderBoard> | null,
) {
  const { Box, Button, Text } = elements
  const milestone = v.milestones.find(m => m.id === id)
  if (!milestone) {
    return <Text dimColor>로드맵에 마일스톤이 없습니다.</Text>
  }
  const doc = v.docs[id]
  const phases = board ? [] : (doc?.phases ?? [])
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

      {board}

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
