import { useEffect, useState } from 'react'
import type { UserRole } from '../api/types'
import {
  useAddMember,
  MEMBER_SEARCH_MIN_CHARS,
  useMemberSearch,
  useMembers,
  useRemoveMember,
  useSetManager,
} from '../hooks/data'
import { ErrorBanner, Spinner } from './ui'
import { TransferOwnership } from './TransferOwnership'

interface Props {
  engagementId: string
  ownerId: string | null
  currentUserId: string
  currentUserRole: UserRole | undefined
}

/**
 * Engagement members panel. Every member sees the roster read-only; admins and
 * engagement-managers additionally get add/remove/grant controls. These controls
 * only *reflect* permissions — the backend remains the enforcement boundary. The
 * owner has no remove/revoke controls (owner-protected server-side too).
 */
export function MembersPanel({ engagementId, ownerId, currentUserId, currentUserRole }: Props) {
  const membersQ = useMembers(engagementId)
  const add = useAddMember(engagementId)
  const remove = useRemoveMember(engagementId)
  const setManager = useSetManager(engagementId)

  const list = membersQ.data ?? []
  const myMembership = list.find((m) => m.user_id === currentUserId)
  const canManage =
    currentUserRole === 'admin' ||
    currentUserRole === 'root' ||
    (myMembership?.is_manager ?? false)
  // Unseating a manager (revoking the right, or removing them) is reserved to the
  // owner and instance admins/root, so managers cannot remove one another.
  // Mirrors the server gate.
  const canUnseatManager =
    currentUserRole === 'admin' ||
    currentUserRole === 'root' ||
    currentUserId === ownerId
  // Transferring ownership is a higher bar than managing members: only the
  // current owner or an instance admin/root may initiate it (mirrors the server
  // gate). A plain manager cannot hand the engagement to someone else.
  const canTransfer =
    currentUserRole === 'admin' ||
    currentUserRole === 'root' ||
    currentUserId === ownerId

  // Debounced search; only managers may call the search endpoint.
  const [q, setQ] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  useEffect(() => {
    const t = setTimeout(() => setDebouncedQ(q), 250)
    return () => clearTimeout(t)
  }, [q])
  const search = useMemberSearch(engagementId, debouncedQ, canManage)

  return (
    <>
    <section className="panel stack" aria-label="Members">
      <div className="spread">
        <h2 style={{ margin: 0, fontSize: 16 }}>Members</h2>
        <span className="muted">{list.length}</span>
      </div>
      <ErrorBanner error={membersQ.error || remove.error || setManager.error || add.error} />
      {membersQ.isLoading && <Spinner />}

      <div className="stack">
        {list.map((m) => {
          const isOwner = m.user_id === ownerId
          const grantable = m.user_role === 'lead' || m.user_role === 'admin'
          const editable = canManage && !isOwner && (!m.is_manager || canUnseatManager)
          return (
            <div key={m.user_id} className="member-row spread">
              <div>
                <strong>{m.name}</strong>{' '}
                <span className="muted" style={{ fontSize: 13 }}>
                  {m.email}
                </span>
                <div className="row" style={{ gap: 6, marginTop: 2 }}>
                  <span className="badge">{m.user_role}</span>
                  {/* The owner always holds manager rights, so "manager" is
                      redundant on the owner row — show only "owner". A non-owner
                      manager still shows "manager", where it carries information. */}
                  {m.is_manager && !isOwner && (
                    <span className="badge in_progress">manager</span>
                  )}
                  {isOwner && <span className="badge completed">owner</span>}
                </div>
              </div>

              {editable && (
                <div className="row" style={{ gap: 6 }}>
                  {m.is_manager ? (
                    <button
                      onClick={() => setManager.mutate({ userId: m.user_id, grant: false })}
                      disabled={setManager.isPending}
                    >
                      Revoke manager
                    </button>
                  ) : (
                    grantable && (
                      <button
                        onClick={() => setManager.mutate({ userId: m.user_id, grant: true })}
                        disabled={setManager.isPending}
                      >
                        Make manager
                      </button>
                    )
                  )}
                  <button onClick={() => remove.mutate(m.user_id)} disabled={remove.isPending}>
                    Remove
                  </button>
                </div>
              )}
            </div>
          )
        })}
      </div>

      {canManage && (
        <div className="stack" style={{ marginTop: 8 }}>
          <label htmlFor="member-search">Add a member</label>
          <input
            id="member-search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search by name or email"
            autoComplete="off"
          />
          {q.trim().length > 0 && q.trim().length < MEMBER_SEARCH_MIN_CHARS && (
            <span className="muted" style={{ fontSize: 13 }}>
              Type at least {MEMBER_SEARCH_MIN_CHARS} characters to search.
            </span>
          )}
          {search.isFetching && (
            <span className="muted" style={{ fontSize: 13 }}>
              Searching…
            </span>
          )}
          {search.data && search.data.length > 0 && (
            <div className="search-results stack" role="listbox" aria-label="User search results">
              {search.data.map((u) => (
                <button
                  key={u.id}
                  type="button"
                  className="search-result spread"
                  onClick={() => add.mutate(u.id, { onSuccess: () => setQ('') })}
                  disabled={add.isPending}
                >
                  <span>
                    <strong>{u.name}</strong>{' '}
                    <span className="muted">{u.email}</span>
                  </span>
                  <span className="muted">Add</span>
                </button>
              ))}
            </div>
          )}
          {search.data && debouncedQ.trim().length >= MEMBER_SEARCH_MIN_CHARS && search.data.length === 0 && !search.isFetching && (
            <span className="muted" style={{ fontSize: 13 }}>
              No matching users.
            </span>
          )}
        </div>
      )}
    </section>

    {canTransfer && (
      <TransferOwnership engagementId={engagementId} members={list} ownerId={ownerId} />
    )}
    </>
  )
}
