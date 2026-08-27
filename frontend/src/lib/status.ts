import type { CoverageStatus, EngagementStatus } from '../api/types'

export const STATUS_LABELS: Record<CoverageStatus, string> = {
  not_started: 'Not started',
  in_progress: 'In progress',
  completed: 'Completed',
  blocked: 'Blocked',
  not_applicable: 'N/A',
}

export const STATUS_ORDER: CoverageStatus[] = [
  'not_started',
  'in_progress',
  'completed',
  'blocked',
  'not_applicable',
]

// --- Engagement lifecycle status -------------------------------------------
export const ENGAGEMENT_STATUS_LABELS: Record<EngagementStatus, string> = {
  planning: 'Planning',
  active: 'Active',
  on_hold: 'On hold',
  completed: 'Completed',
  cancelled: 'Cancelled',
}

// Lifecycle order for the status control (planning → active → on_hold →
// completed/cancelled), matching the backend enum's intent.
export const ENGAGEMENT_STATUS_ORDER: EngagementStatus[] = [
  'planning',
  'active',
  'on_hold',
  'completed',
  'cancelled',
]

// Reuse the shared coverage-badge palette so engagement badges match the design:
// planning = neutral grey, active = blue (in progress), on_hold = amber,
// completed = green (done), cancelled = muted red.
export const ENGAGEMENT_STATUS_BADGE: Record<EngagementStatus, string> = {
  planning: 'not_started',
  active: 'eng_active',
  on_hold: 'in_progress',
  completed: 'completed',
  cancelled: 'blocked',
}
