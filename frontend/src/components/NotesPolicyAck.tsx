import { useState } from 'react'
import type { NotesPolicy } from '../api/types'
import { useAcknowledgeNotesPolicy } from '../hooks/data'
import { ErrorBanner } from './ui'

/**
 * The one-time notes-policy acknowledgment, shown in place of the notes editor
 * until the user accepts. Acceptance posts to the server (the recorded, versioned
 * acknowledgment) — the server is the real gate; this UI just collects consent.
 */
export function NotesPolicyAck({ policy }: { policy: NotesPolicy }) {
  const ack = useAcknowledgeNotesPolicy()
  const [agreed, setAgreed] = useState(false)

  return (
    <div className="notes-ack stack" aria-label="Notes policy acknowledgment">
      <div className="policy-text">{policy.text}</div>
      <ErrorBanner error={ack.error} />
      <label className="row" style={{ gap: 6, alignItems: 'center', margin: 0 }}>
        <input
          type="checkbox"
          checked={agreed}
          onChange={(e) => setAgreed(e.target.checked)}
          style={{ width: 'auto' }}
        />
        I understand and agree.
      </label>
      <div>
        <button
          className="primary"
          disabled={!agreed || ack.isPending}
          onClick={() => ack.mutate()}
        >
          {ack.isPending ? 'Recording…' : 'I understand and agree'}
        </button>
      </div>
    </div>
  )
}
