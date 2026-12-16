import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'dragon-shine-planning-pane',
  component: 'Pane',
  requestId: 'dragon-shine-planning',
  props: { title: '마일스톤', isFocused: false, bodyColumns: 40, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

const item = (id: number, area: string, group: string, title: string, step: string, more: object = {}) => ({
  id, area, group, title, step, owner: '', blocked: '', branch: '', see: '', asked: '', detail: '', files: [], feedback: '', approved: '', ...more,
})

const BOARD = {
  milestone: 'M1',
  updated: '2026-01-02 10:00',
  areas: [{ area: '화면', owner: 'lead_ui', covers: '' }, { area: '전투', owner: 'lead_battle', covers: '' }],
  stages: [{ name: '첫 합치기', goal: '보상까지', step: '시험 중' }, { name: '둘째 합치기', goal: '', step: '만드는 중' }],
  items: [
    item(1, '화면', '창', '보통 일', '만드는 중', { detail: '왜 하는지 설명' }),
    item(2, '화면', '상점', '고를 일', '합쳐짐', { see: 'A와 B 중 고르기', asked: 'T1' }),
    item(3, '전투', '적', '끝난 일', '끝남', { feedback: '첫 합치기' }),
  ],
  dropped: [],
}

const FILES: Record<string, string> = {
  '/game/shine.config.json': '{"project":"테스트 게임"}',
  '/game/docs/ROADMAP.md': '| M0 | ⏳ 사용자 시험 대기 | 앞 일 | 없음 |\n| M1 | ▶ 진행 중 | 주제 | `docs/milestones/M1.md` |\n',
  '/game/docs/milestones/M1.md': '- **한 줄 개념**: 개념\n\n## Phase 1 — 옛 단계\n- ⬜ 문서에 남은 옛 항목 — 왜: 이유\n',
  '/game/.shine/board.json': JSON.stringify(BOARD),
}

test('현황판: 볼 것은 접혀 있어도 보이고, 분류를 펴면 나머지가, 누르면 설명이 나온다', async ($, on) => {
  const files = { ...FILES }
  const at = (path: string) => path.replace(/\\/g, '/').replace(/^[A-Za-z]:/, '') // 윈도우에서는 C:\game\…으로 온다
  on('command.register', () => ({ value: { command: 'shine' } }))
  on('tool.register', () => ({ value: { tool: 'open_pane' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/game' }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.stat', (_, e) => {
    const body = files[at(e.path)]
    if (body === undefined) {
      return { deny: '없음' }
    }

    return { value: { mtimeMs: body.length, size: body.length, kind: 'file', isLink: false } }
  })
  on('fs.read', (_, e) => {
    const body = files[at(e.path)]
    if (body === undefined) {
      return { deny: '없음' }
    }

    return { value: body }
  })
  on('fs.write', (_, e) => {
    files[at(e.path)] = e.text

    return { value: undefined }
  })
  await $.session.start({ cwd: '/game', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const has = async (text: RegExp) => Boolean(await ui.find({ type: 'Text', text }))
  expect(await has(/끝남 1\/3/)).toBe(true)
  expect(await has(/▶ 첫 합치기 시험 중/)).toBe(true)
  expect(await has(/상점 › 고를 일/)).toBe(true)
  expect(await has(/A와 B 중 고르기/)).toBe(true)
  expect(await has(/보통 일/)).toBe(false)
  expect(await has(/옛 항목/)).toBe(false)

  await ui.press({ key: 'area-화면' })
  expect(await has(/보통 일/)).toBe(true)
  await ui.press({ key: 'item-1' })
  expect(Boolean(await ui.find({ type: 'Markdown' }))).toBe(true)

  await ui.press({ key: 'check-2' })
  expect(JSON.parse(files['/game/.shine/board-checks.json'] ?? '{}')).toEqual({ '2': 'T1' })
  expect(await has(/상점 › 고를 일/)).toBe(false)
  await ui.unmount()
})
