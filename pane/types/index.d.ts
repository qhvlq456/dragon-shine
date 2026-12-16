export type ItemState = 'done' | 'built' | 'todo'
export type PlanItem = { text: string; why: string; state: ItemState }
export type PlanPhase = { title: string; goal: string; items: PlanItem[] }
export type RoadmapMilestone = { id: string; status: string; theme: string; doc: string }
export type ChildSession = { name: string; title: string; state: string; summary: string }
export type ChangeEntry = { time: string; text: string }
export type BoardStep = '할 일' | '만드는 중' | '시험 통과' | '합쳐짐' | '끝남'
// 개발 현황판 한 항목(소분류). scripts/board.py가 .shine/board.json에 쓴다.
// see: 사용자가 볼 것 한 줄(없으면 빈 글), asked: 물은 때. files: 펼치면 보일 그림(png)·html 경로.
// feedback: 이 항목이 나온 중간 단계 이름(사용자 피드백일 때만).
export type BoardItem = {
  id: number
  area: string
  group: string
  title: string
  step: BoardStep
  owner: string
  blocked: string
  branch: string
  see: string
  asked: string
  detail: string
  files: string[]
  feedback: string
  approved: string
}
export type BoardArea = { area: string; owner: string; covers: string }
export type BoardStage = { name: string; goal: string; step: string }
export type DroppedItem = { id: number; area: string; title: string; reason: string; droppedAt: string }
export type Board = {
  milestone: string
  updated: string
  areas: BoardArea[]
  stages: BoardStage[]
  items: BoardItem[]
  dropped: DroppedItem[]
}
// 사용자가 패널에서 누른 확인 표시: 항목 번호 → 그때의 asked. 다시 물으면 asked가 달라져 표시가 풀린다.
export type BoardChecks = Record<string, string>
export type MilestoneStatus = {
  updated: string
  now: string
  nowWhy: string
  changes: ChangeEntry[]
  sessions: ChildSession[]
}
export type DecisionEntry = { date: string; text: string; reason: string }
export type MilestoneDoc = { concept: string; phases: PlanPhase[]; decisions: DecisionEntry[] }
export type PlanView = {
  project: string
  milestones: RoadmapMilestone[]
  activeId: string
  docs: Record<string, MilestoneDoc>
  later: string[]
  status: MilestoneStatus | null
  board: Board | null
  checks: BoardChecks
  problems: string[]
}

declare module 'claude-code' {
  interface PluginState {
    'dragon-shine-planning-pane': {
      view: Shaped<PlanView>
      tab: Shaped<string>
      // 사용자가 눌러서 기본 펼침 상태를 뒤집은 칸(예: 'M1/Phase 1', 'M1/결정', '기록')
      toggled: Shaped<string[]>
    }
  }
}
