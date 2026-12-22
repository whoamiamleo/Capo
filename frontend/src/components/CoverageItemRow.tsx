import { useState, type ReactNode } from 'react'
import type { CoverageItemPatch } from '../api/endpoints'
import type { CoverageItem, NotesPolicy, TestCase } from '../api/types'
import { STATUS_LABELS, STATUS_ORDER } from '../lib/status'
import { safeHttpUrl } from '../lib/url'
import { NotesPolicyAck } from './NotesPolicyAck'
import { NotesPolicyView } from './NotesPolicyView'
import { PriorityBadge, StatusBadge } from './ui'

interface Props {
  item: CoverageItem
  testCase: TestCase | undefined
  currentUserId: string
  onUpdate: (patch: CoverageItemPatch) => void
  pending: boolean
  /** When the policy is enabled, a reminder shows near the notes field and notes
   *  editing is gated behind acknowledgment. */
  notesPolicy?: NotesPolicy
  /** The "Chain suggestions" section, rendered inside this card below a divider.
   *  Composed by the board, which owns navigation between cards. */
  suggestions?: ReactNode
}

export function CoverageItemRow({
  item,
  testCase,
  currentUserId,
  onUpdate,
  pending,
  notesPolicy,
  suggestions,
}: Props) {
  const [open, setOpen] = useState(false)
  const serverNotes = item.notes ?? ''
  const [notes, setNotes] = useState(serverNotes)
  // The server value the draft was last in step with. When the server moves on
  // (a teammate saved, or our own save landed), an untouched draft follows it.
  // A draft with unsaved edits is kept, and the change is flagged instead, so
  // neither side's text is lost silently.
  const [base, setBase] = useState(serverNotes)
  if (serverNotes !== base && (notes === base || notes === serverNotes)) {
    setBase(serverNotes)
    setNotes(serverNotes)
  }
  const remoteChanged = serverNotes !== base

  // Only ever render the reference as a link if it is a safe http(s) URL. The
  // server guarantees this, but React does not sanitize hrefs, so a bad value must
  // never become a clickable link here either.
  const referenceUrl = safeHttpUrl(testCase?.reference_url)

  const assignedToMe = item.assigned_to === currentUserId
  const assignment = assignedToMe
    ? 'Assigned to you'
    : item.assigned_to
      ? 'Assigned to a teammate'
      : 'Unassigned'

  // Claim state, derived from the assignment the card already renders. It drives
  // the card's surface because on a live engagement the question the board has to
  // answer at a glance is "what can I pick up, and what is someone already on".
  // Pwned is not that question: it has a checkbox and a flame of its own, so it
  // does not get to spend the card as well.
  const claim = assignedToMe ? 'mine' : item.assigned_to ? 'taken' : 'open'

  return (
    <div className={`cov-item claim-${claim}`}>
      <div className="spread">
        <div>
          <div className="code">{testCase?.external_id ?? '—'}</div>
          <div className="title">{testCase?.name ?? 'Unknown test case'}</div>
        </div>
        <div className="row" style={{ flexWrap: 'wrap', justifyContent: 'flex-end' }}>
          <StatusBadge status={item.status} />
          {testCase && <PriorityBadge priority={testCase.base_priority} />}
          <label className="sr-hidden" htmlFor={`status-${item.id}`} style={{ display: 'none' }}>
            Status
          </label>
          <select
            id={`status-${item.id}`}
            aria-label="Status"
            value={item.status}
            disabled={pending}
            onChange={(e) =>
              onUpdate({ status: e.target.value as CoverageItem['status'] })
            }
            style={{ width: 'auto' }}
          >
            {STATUS_ORDER.map((s) => (
              <option key={s} value={s}>
                {STATUS_LABELS[s]}
              </option>
            ))}
          </select>
          <button
            disabled={pending}
            onClick={() => onUpdate({ assigned_to: assignedToMe ? null : currentUserId })}
          >
            {assignedToMe ? 'Unclaim' : 'Claim'}
          </button>
          <button onClick={() => setOpen((v) => !v)} aria-expanded={open}>
            {open ? 'Hide' : 'Details'}
          </button>
        </div>
      </div>

      <div
        className="row"
        style={{ marginTop: 6, gap: 16, flexWrap: 'wrap', fontSize: 13 }}
      >
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, margin: 0 }}>
          <input
            type="checkbox"
            checked={item.chaining_flag}
            disabled={pending}
            onChange={(e) => onUpdate({ chaining_flag: e.target.checked })}
            style={{ width: 'auto' }}
          />
          Pwned{item.chaining_flag ? ' 🔥' : ''}
        </label>
        <span className="muted">{assignment}</span>
      </div>

      {open && (
        <div className="cov-detail stack">
          <div>
            <label htmlFor={`notes-${item.id}`}>Notes</label>
            {notesPolicy?.enabled && (
              <p className="notes-reminder">{notesPolicy.reminder}</p>
            )}
            {/* Always-available, read-only view of the full policy text. */}
            {notesPolicy && <NotesPolicyView policy={notesPolicy} />}
            {notesPolicy?.enabled && !notesPolicy.acknowledged ? (
              <NotesPolicyAck policy={notesPolicy} />
            ) : (
              <>
                <textarea
                  id={`notes-${item.id}`}
                  className="notes-input"
                  rows={3}
                  // The API refuses longer notes (every board load carries them).
                  maxLength={50000}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                />
                {remoteChanged && (
                  <p className="notes-conflict" role="status">
                    A teammate updated these notes while you were editing.{' '}
                    <button
                      type="button"
                      onClick={() => {
                        setNotes(serverNotes)
                        setBase(serverNotes)
                      }}
                    >
                      Load latest
                    </button>
                  </p>
                )}
                <div style={{ marginTop: 6 }}>
                  <button
                    disabled={pending || notes === serverNotes}
                    onClick={() => onUpdate({ notes })}
                  >
                    Save notes
                  </button>
                </div>
              </>
            )}
          </div>
          {referenceUrl && (
            <div>
              <a
                href={referenceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="reference-link"
              >
                {/* Methodology-neutral: reference_url is whatever the methodology
                    authored, so the label must not name one (WSTG, PTES, ATT&CK). */}
                View reference ↗
              </a>
            </div>
          )}
        </div>
      )}

      {/* What this finding points at next, when it is Pwned and chains anywhere. */}
      {suggestions}
    </div>
  )
}
