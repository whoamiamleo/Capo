import { useState } from 'react'
import type { MemberDetail } from '../api/types'
import { useTransferOwner } from '../hooks/data'
import { ErrorBanner } from './ui'

/** A member may OWN an engagement only if their global role can (lead/admin/root);
 *  consultants manage nothing and cannot own. Mirrors the server eligibility rule. */
function canOwn(m: MemberDetail): boolean {
  return m.user_role === 'lead' || m.user_role === 'admin' || m.user_role === 'root'
}

/**
 * Transfer ownership of an engagement to another member. Rendered only for
 * permitted users (current owner + admin/root) by the parent; the server enforces
 * the same boundary regardless.
 *
 * Targets are restricted to eligible members already on the engagement — an admin
 * or lead who can own. Consultants are never offered (they cannot own), and there
 * is deliberately no "add + transfer" shortcut: add the person as a member first,
 * then transfer. A GitHub-style type-to-confirm guards the hand-over, and the copy
 * spells out that the current owner becomes a plain member afterwards.
 */
export function TransferOwnership({
  engagementId,
  members,
  ownerId,
}: {
  engagementId: string
  members: MemberDetail[]
  ownerId: string | null
}) {
  const transfer = useTransferOwner(engagementId)
  const [open, setOpen] = useState(false)
  const [targetId, setTargetId] = useState('')
  const [confirmText, setConfirmText] = useState('')

  // Eligible = a member who can own, and is not already the owner.
  const eligible = members.filter((m) => m.user_id !== ownerId && canOwn(m))
  const target = eligible.find((m) => m.user_id === targetId)
  const matches = !!target && confirmText.trim() === target.name

  const reset = () => {
    setOpen(false)
    setTargetId('')
    setConfirmText('')
  }

  const onTransfer = () => {
    if (!matches || !target) return
    transfer.mutate(target.user_id, { onSuccess: reset })
  }

  return (
    <section className="panel stack" aria-label="Transfer ownership">
      <h2 style={{ margin: 0, fontSize: 16 }}>Transfer ownership</h2>

      {eligible.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          Add an admin or lead as a member first — only they are eligible to become
          the owner.
        </p>
      ) : !open ? (
        <div>
          <button onClick={() => setOpen(true)}>Transfer ownership…</button>
        </div>
      ) : (
        <div className="stack">
          <p className="muted" style={{ margin: 0 }}>
            The new owner gains full control of this engagement and is protected from
            removal. <strong>You will become a plain member</strong> — no longer the
            owner and without manager rights (these can be re-granted afterwards).
          </p>
          <div>
            <label htmlFor="transfer-target">New owner</label>
            <select
              id="transfer-target"
              value={targetId}
              onChange={(e) => {
                setTargetId(e.target.value)
                setConfirmText('')
              }}
            >
              <option value="">Select a member…</option>
              {eligible.map((m) => (
                <option key={m.user_id} value={m.user_id}>
                  {m.name}
                  {m.email ? ` (${m.email})` : ''}
                </option>
              ))}
            </select>
          </div>
          {target && (
            <div>
              <label htmlFor="transfer-confirm">
                Type <strong>{target.name}</strong> to confirm
              </label>
              <input
                id="transfer-confirm"
                value={confirmText}
                onChange={(e) => setConfirmText(e.target.value)}
                autoComplete="off"
              />
            </div>
          )}
          <ErrorBanner error={transfer.error} />
          <div className="row" style={{ gap: 8 }}>
            <button className="primary" disabled={!matches || transfer.isPending} onClick={onTransfer}>
              {transfer.isPending ? 'Transferring…' : 'Transfer ownership'}
            </button>
            <button onClick={reset} disabled={transfer.isPending}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
