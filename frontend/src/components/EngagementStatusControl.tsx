import type { EngagementStatus, UserRole } from '../api/types'
import { useMembers, useUpdateEngagementStatus } from '../hooks/data'
import {
  ENGAGEMENT_STATUS_BADGE,
  ENGAGEMENT_STATUS_LABELS,
  ENGAGEMENT_STATUS_ORDER,
} from '../lib/status'
import { ErrorBanner } from './ui'

interface Props {
  engagementId: string
  status: EngagementStatus
  ownerId: string | null
  currentUserId: string
  currentUserRole: UserRole | undefined
}

/** The engagement lifecycle badge, plus — for managers — a control to change it.
 *
 * Manager gating mirrors the server's ``require_engagement_manager`` on
 * ``PATCH /engagements/{id}``: owner, engagement-manager, or instance admin/root.
 * A plain member sees the badge only, with no edit affordance — the same request
 * the server would answer with 403 is never offered. The server remains the
 * enforcement point; this only avoids showing an unusable control.
 */
export function EngagementStatusBadge({ status }: { status: EngagementStatus }) {
  return (
    <span className={`badge ${ENGAGEMENT_STATUS_BADGE[status]}`}>
      {ENGAGEMENT_STATUS_LABELS[status]}
    </span>
  )
}

export function EngagementStatusControl({
  engagementId,
  status,
  ownerId,
  currentUserId,
  currentUserRole,
}: Props) {
  const membersQ = useMembers(engagementId)
  const update = useUpdateEngagementStatus(engagementId)

  const myMembership = (membersQ.data ?? []).find((m) => m.user_id === currentUserId)
  const canManage =
    currentUserRole === 'admin' ||
    currentUserRole === 'root' ||
    currentUserId === ownerId ||
    (myMembership?.is_manager ?? false)

  if (!canManage) {
    // Read-only: the badge, no dropdown, no edit affordance.
    return <EngagementStatusBadge status={status} />
  }

  return (
    <span className="row" style={{ gap: 8, alignItems: 'center' }}>
      <EngagementStatusBadge status={status} />
      <label htmlFor="engagement-status" className="sr-hidden" style={{ display: 'none' }}>
        Engagement status
      </label>
      <select
        id="engagement-status"
        aria-label="Engagement status"
        value={status}
        disabled={update.isPending}
        onChange={(e) => update.mutate(e.target.value as EngagementStatus)}
        style={{ width: 'auto' }}
      >
        {ENGAGEMENT_STATUS_ORDER.map((s) => (
          <option key={s} value={s}>
            {ENGAGEMENT_STATUS_LABELS[s]}
          </option>
        ))}
      </select>
      {update.error && <ErrorBanner error={update.error} />}
    </span>
  )
}
