export type ItemState = 'done' | 'built' | 'todo'
export type PlanItem = { text: string; why: string; state: ItemState }
export type PlanPhase = { title: string; goal: string; items: PlanItem[] }
export type RoadmapMilestone = { id: string; status: string; theme: string; doc: string }
export type ChildSession = { name: string; title: string; state: string; summary: string }
export type ChangeEntry = { time: string; text: string }
export type MilestoneStatus = {
  updated: string
  now: string
  nowWhy: string
  changes: ChangeEntry[]
  needsYou: string[]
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
