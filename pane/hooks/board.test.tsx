import { expect, test } from 'claude-code/testing'

const PANE = {
  plugin: 'dragon-shine-planning-pane',
  component: 'Pane',
  requestId: 'dragon-shine-planning',
  props: { title: '마일스톤', isFocused: false, bodyColumns: 40, placement: 'dock', scroll: { offset: 0, bodyRows: 40 }, view: {} },
} as const

const item = (id: number, area: string, group: string, title: string, step: string, more: object = {}) => ({
  id, area, group, title, step, owner: '', blocked: '', branch: '', detail: '', files: [], feedback: '', approved: '', ...more,
})

const BOARD = {
  milestone: 'M1',
  updated: '2026-01-02 10:00',
  areas: [{ area: '화면', owner: 'lead_ui', covers: '' }, { area: '전투', owner: 'lead_battle', covers: '' }],
  stages: [{ name: '첫 합치기', goal: '보상까지', step: '시험 중' }, { name: '둘째 합치기', goal: '', step: '만드는 중' }],
  items: [
    item(1, '화면', '창', '보통 일', '만드는 중', { detail: '왜 하는지 설명' }),
    item(2, '화면', '상점', '상품 줄', '합쳐짐', { blocked: '그림 기다림' }),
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

test('현황판: 분류를 펴면 항목이, 항목을 누르면 설명이 나오고, 누를 것은 펼치기뿐이다', async ($, on) => {
  const at = (path: string) => path.replace(/\\/g, '/').replace(/^[A-Za-z]:/, '') // 윈도우에서는 C:\game\…으로 온다
  on('command.register', () => ({ value: { command: 'shine' } }))
  on('tool.register', () => ({ value: { tool: 'open_pane' } }))
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('session.start', (_, e) => ({ cwd: e.cwd }))
  on('session.cwd', () => ({ value: '/game' }))
  on('clock.every', () => ({ value: undefined }))
  on('fs.stat', (_, e) => {
    const body = FILES[at(e.path)]
    if (body === undefined) {
      return { deny: '없음' }
    }

    return { value: { mtimeMs: body.length, size: body.length, kind: 'file', isLink: false } }
  })
  on('fs.read', (_, e) => {
    const body = FILES[at(e.path)]
    if (body === undefined) {
      return { deny: '없음' }
    }

    return { value: body }
  })
  on('fs.write', () => {
    throw new Error('패널은 파일을 쓰지 않는다')
  })
  await $.session.start({ cwd: '/game', surface: 'desktop', isInteractive: true })

  const ui = await $.ui.mount({ ...PANE, surface: 'desktop' })
  const has = async (text: RegExp) => Boolean(await ui.find({ type: 'Text', text }))
  expect(await has(/끝남 1\/3/)).toBe(true)
  expect(await has(/▶ 첫 합치기 시험 중/)).toBe(true)
  expect(await has(/보통 일/)).toBe(false)
  expect(await has(/옛 항목/)).toBe(false)

  await ui.press({ key: 'area-화면' })
  expect(await has(/보통 일/)).toBe(true)
  expect(await has(/막힘: 그림 기다림/)).toBe(true)
  await ui.press({ key: 'item-1' })
  expect(Boolean(await ui.find({ type: 'Markdown' }))).toBe(true)
  expect(Boolean(await ui.find({ type: 'Button', text: /봤으면|확인함/ }))).toBe(false)
  await ui.unmount()
})
