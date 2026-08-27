// Small presentational helpers. All user-supplied content is rendered as text
// (JSX escapes by default); we never use dangerouslySetInnerHTML.
import type { CoverageStatus, Priority } from '../api/types'
import { STATUS_LABELS } from '../lib/status'

export function StatusBadge({ status }: { status: CoverageStatus }) {
  return <span className={`badge ${status}`}>{STATUS_LABELS[status]}</span>
}

export function PriorityBadge({ priority }: { priority: Priority }) {
  return <span className={`badge ${priority}`}>{priority}</span>
}

export function ProgressBar({ percent }: { percent: number }) {
  const clamped = Math.max(0, Math.min(100, percent))
  return (
    <div className="progress" role="progressbar" aria-valuenow={clamped}>
      <span style={{ width: `${clamped}%` }} />
    </div>
  )
}

export function ErrorBanner({ error }: { error: unknown }) {
  if (!error) return null
  const message = error instanceof Error ? error.message : 'Something went wrong'
  return (
    <p className="error" role="alert">
      {message}
    </p>
  )
}

export function Spinner({ label = 'Loading…' }: { label?: string }) {
  return (
    <p className="muted" role="status">
      {label}
    </p>
  )
}
