import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useDeleteEngagement } from '../hooks/data'
import { ErrorBanner } from './ui'

/**
 * Destructive engagement delete with GitHub-style type-to-confirm. Rendered only
 * for permitted users (owner + admin/root) by the parent; the server enforces the
 * same boundary regardless. The Delete button stays disabled until the typed name
 * exactly matches the engagement's name.
 */
export function DeleteEngagement({ engagementId, name }: { engagementId: string; name: string }) {
  const navigate = useNavigate()
  const del = useDeleteEngagement()
  const [open, setOpen] = useState(false)
  const [confirmText, setConfirmText] = useState('')
  const matches = confirmText === name

  const onDelete = () => {
    if (!matches) return
    del.mutate(engagementId, { onSuccess: () => navigate('/engagements') })
  }

  return (
    <section className="panel stack danger-zone" aria-label="Danger zone">
      <h2 style={{ margin: 0, fontSize: 16 }}>Danger zone</h2>
      {!open ? (
        <div>
          <button className="danger" onClick={() => setOpen(true)}>
            Delete engagement
          </button>
        </div>
      ) : (
        <div className="stack">
          <p className="muted" style={{ margin: 0 }}>
            This permanently deletes <strong>{name}</strong> and all its coverage data
            and chain findings. <strong>This cannot be undone.</strong>
          </p>
          <div>
            <label htmlFor="confirm-name">
              Type <strong>{name}</strong> to confirm
            </label>
            <input
              id="confirm-name"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              autoComplete="off"
            />
          </div>
          <ErrorBanner error={del.error} />
          <div className="row" style={{ gap: 8 }}>
            <button className="danger" disabled={!matches || del.isPending} onClick={onDelete}>
              {del.isPending ? 'Deleting…' : 'Delete this engagement'}
            </button>
            <button
              onClick={() => {
                setOpen(false)
                setConfirmText('')
              }}
              disabled={del.isPending}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
