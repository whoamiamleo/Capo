import { useMemo, useState } from 'react'
import { useAuditLog } from '../hooks/data'
import { ErrorBanner, Spinner } from '../components/ui'

// The closed set of security event types (mirrors the backend AuditEventType).
const EVENT_TYPES = [
  'login_success',
  'login_failure',
  'logout',
  'role_change',
  'user_created',
  'user_deleted',
  'ownership_transferred',
  'member_added',
  'member_removed',
  'manager_granted',
  'manager_revoked',
  'engagement_deleted',
  'registration_allowed',
  'registration_duplicate',
  'registration_rejected',
  'email_verified',
  'verification_resent',
  'email_send_failed',
  'password_reset_requested',
  'verification_link_issued',
  'password_reset',
  'password_changed',
  'settings_changed',
  'create_root',
  'catalogue_changed',
  'rate_limit_triggered',
] as const

// --- Presentation helpers (no logic/state, purely how records render) --------

/** Readable UTC on a single line: "2026-07-09 16:54:32". */
function formatUtc(iso: string): string {
  return new Date(iso).toISOString().replace('T', ' ').slice(0, 19)
}

/** Humanize an arbitrary detail key: "added_registration_domain" → "added
 *  registration domain". Generic — never hardcoded per event type. */
function humanizeKey(key: string): string {
  return key.replace(/_/g, ' ').trim()
}

/** Render an arbitrary detail value to a short readable string. */
function formatDetailValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—'
  if (Array.isArray(value)) return value.map(formatDetailValue).join(', ')
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/** Map an outcome to a badge tone consistent with the app's badge palette. */
function outcomeBadgeClass(outcome: string): string {
  switch (outcome) {
    case 'success':
      return 'badge completed'
    case 'failure':
      return 'badge blocked'
    case 'rejected':
      return 'badge medium'
    default:
      return 'badge info'
  }
}

/** The Detail cell: humanized key/value pills instead of raw JSON. Handles any
 *  key set gracefully; an empty/absent detail shows a muted em-dash. */
function DetailCell({ detail }: { detail: Record<string, unknown> | null }) {
  const entries = detail ? Object.entries(detail) : []
  if (entries.length === 0) return <span className="muted">—</span>
  return (
    <div className="detail-pills">
      {entries.map(([key, value]) => (
        <span className="detail-pill" key={key}>
          <span className="detail-key">{humanizeKey(key)}</span>
          <span className="detail-val">{formatDetailValue(value)}</span>
        </span>
      ))}
    </div>
  )
}

/**
 * Security audit log viewer — ROOT ONLY (route-guarded; the server enforces root
 * on the endpoint and is the boundary). Read-only, append-only: there is no way
 * to edit or delete records from here or via the API. Basic filtering by event
 * type; records show the actor/target identity snapshot so they stay attributable
 * after the referenced accounts are deleted.
 */
export function AuditLogPage() {
  const [eventType, setEventType] = useState('')
  const auditQ = useAuditLog({ event_type: eventType || undefined })
  // Pages can overlap if records arrive while paging, so each id is shown once.
  const rows = useMemo(() => {
    const seen = new Set<string>()
    return (auditQ.data?.pages ?? []).flat().filter((r) => !seen.has(r.id) && !!seen.add(r.id))
  }, [auditQ.data])

  const who = (email: string | null, name: string | null) =>
    email || name ? `${name ?? '—'} (${email ?? '—'})` : null

  return (
    <div className="stack">
      <h1 style={{ marginBottom: 0 }}>Security audit log</h1>
      <p className="muted" style={{ margin: 0, fontSize: 13 }}>
        Append-only record of security-significant events. Records are never edited
        or deleted.
      </p>
      <ErrorBanner error={auditQ.error} />

      <div className="row" style={{ gap: 8, alignItems: 'center' }}>
        <label htmlFor="event-filter" style={{ margin: 0 }}>
          Event type
        </label>
        <select
          id="event-filter"
          aria-label="Filter by event type"
          value={eventType}
          onChange={(e) => setEventType(e.target.value)}
          style={{ width: 'auto' }}
        >
          <option value="">All events</option>
          {EVENT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
      </div>

      <section className="panel" aria-label="Audit records">
        {auditQ.isLoading ? (
          <Spinner />
        ) : rows.length === 0 ? (
          <p className="muted">No audit records match.</p>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="audit-table">
              <thead>
                <tr>
                  <th>Time (UTC)</th>
                  <th>Event</th>
                  <th>Outcome</th>
                  <th>Actor</th>
                  <th>Target</th>
                  <th>Source IP</th>
                  <th>Detail</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const actor = who(r.actor_email, r.actor_name)
                  const target = who(r.target_email, r.target_name)
                  return (
                    <tr key={r.id}>
                      <td className="audit-time">{formatUtc(r.created_at)}</td>
                      <td>
                        <span className="badge info">{r.event_type}</span>
                      </td>
                      <td>
                        {r.outcome ? (
                          <span className={outcomeBadgeClass(r.outcome)}>{r.outcome}</span>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>{actor ?? <span className="muted">—</span>}</td>
                      <td>{target ?? <span className="muted">—</span>}</td>
                      <td>
                        {r.source_ip ? (
                          <span className="code">{r.source_ip}</span>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>
                        <DetailCell detail={r.detail} />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {auditQ.hasNextPage && (
          <button
            type="button"
            style={{ marginTop: 12 }}
            onClick={() => auditQ.fetchNextPage()}
            disabled={auditQ.isFetchingNextPage}
          >
            {auditQ.isFetchingNextPage ? 'Loading…' : 'Load older records'}
          </button>
        )}
      </section>
    </div>
  )
}
