import type { CoverageSummary } from '../api/types'
import { STATUS_LABELS, STATUS_ORDER } from '../lib/status'
import { ProgressBar } from './ui'

export function SummaryPanel({ summary }: { summary: CoverageSummary }) {
  return (
    <section className="panel stack" aria-label="Coverage summary">
      <div className="spread">
        <h2 style={{ margin: 0, fontSize: 16 }}>Coverage summary</h2>
        <strong aria-label="completion">{summary.completion_percent}%</strong>
      </div>
      <ProgressBar percent={summary.completion_percent} />
      <div className="row" style={{ flexWrap: 'wrap', gap: 16 }}>
        {STATUS_ORDER.map((status) => (
          <span key={status} className="muted" style={{ fontSize: 13 }}>
            <span className={`badge ${status}`}>{STATUS_LABELS[status]}</span>{' '}
            <strong>{summary.by_status[status] ?? 0}</strong>
          </span>
        ))}
        <span className="muted" style={{ fontSize: 13 }}>
          Total <strong>{summary.total}</strong>
        </span>
      </div>
    </section>
  )
}
