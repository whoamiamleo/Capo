import { useState } from 'react'
import type { NotesPolicy } from '../api/types'

/**
 * Always-available, read-only view of the full current notes policy. After a user
 * acknowledges, the acceptance block disappears; this restores the ability to
 * re-read the policy text at any time. Pulls the single-source-of-truth text and
 * version from the API (`GET /notes-policy`).
 */
export function NotesPolicyView({ policy }: { policy: NotesPolicy }) {
  const [open, setOpen] = useState(false)

  return (
    <div className="notes-policy-view">
      <button
        type="button"
        className="link-button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        {open ? 'Hide notes policy' : 'View notes policy'}
      </button>
      {open && (
        <div className="policy-text" role="region" aria-label="Notes policy">
          {policy.text}
          <div className="muted" style={{ marginTop: 8, fontSize: 12 }}>
            Policy version {policy.version}
          </div>
        </div>
      )}
    </div>
  )
}
