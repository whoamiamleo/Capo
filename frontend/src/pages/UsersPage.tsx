import type { UserAdminView, UserRole } from '../api/types'
import { useMe } from '../hooks/auth'
import { useAllUsers, useDeleteUser, useSetUserRole } from '../hooks/data'
import { ErrorBanner, Spinner } from '../components/ui'

const ROOT_TARGETS: UserRole[] = ['consultant', 'lead', 'admin']
const ADMIN_TARGETS: UserRole[] = ['consultant', 'lead']

/**
 * Admin Users screen — global role management. Visible only to root/admin
 * (route-guarded). Controls *reflect* the backend hierarchy; every change still
 * goes through `assign_user_role`, which is the actual boundary:
 *  - root may set consultant/lead/admin; admin may set consultant/lead only;
 *  - root rows are locked (immutable); the viewer's own row is locked;
 *  - admins cannot edit other admins (revoking admin is root-only).
 * The user id is used only for the role-change call — never displayed.
 */
export function UsersPage() {
  const me = useMe()
  const usersQ = useAllUsers()
  const setRole = useSetUserRole()
  const deleteUser = useDeleteUser()

  const viewerRole = me.data?.role
  const viewerId = me.data?.id
  const targets = viewerRole === 'root' ? ROOT_TARGETS : ADMIN_TARGETS

  const canEdit = (u: UserAdminView): boolean =>
    u.role !== 'root' && // root is immutable
    u.id !== viewerId && // nobody changes their own role
    !(viewerRole === 'admin' && u.role === 'admin') // admins can't change admins

  // Mirrors the server-side deletion matrix (authz.can_delete_user) — the server
  // is still the boundary; this only decides whether to show the control.
  const canDelete = (u: UserAdminView): boolean =>
    u.role !== 'root' && // root never deletable
    u.id !== viewerId && // no self-delete
    (viewerRole === 'root' || (viewerRole === 'admin' && u.role !== 'admin'))

  const change = (u: UserAdminView, newRole: UserRole) => {
    if (newRole === u.role) return
    // Confirm only for the significant privilege grant: promotion to admin.
    if (
      newRole === 'admin' &&
      !window.confirm(`Promote ${u.name} to admin? This grants instance-wide management.`)
    ) {
      return
    }
    setRole.mutate({ userId: u.id, role: newRole })
  }

  const remove = (u: UserAdminView) => {
    if (
      !window.confirm(
        `Delete ${u.name} (${u.email})? This is permanent. Their engagement ` +
          `memberships are removed and assigned work is unassigned; policy ` +
          `acknowledgments are retained for the record.`,
      )
    ) {
      return
    }
    deleteUser.mutate(u.id)
  }

  return (
    <div className="stack">
      <h1 style={{ marginBottom: 0 }}>Users</h1>
      <ErrorBanner error={usersQ.error || setRole.error || deleteUser.error} />

      <section className="panel stack" aria-label="Users">
        {usersQ.isLoading && <Spinner />}
        {usersQ.data?.map((u) => {
          const isYou = u.id === viewerId
          const editable = canEdit(u)
          return (
            <div key={u.id} className="user-row spread">
              <div>
                <strong>{u.name}</strong>{' '}
                {isYou && <span className="badge">you</span>}
                <div className="muted" style={{ fontSize: 13 }}>
                  {u.email}
                </div>
              </div>
              <div className="row" style={{ gap: 8, alignItems: 'center' }}>
                {editable ? (
                  <select
                    aria-label={`Role for ${u.name}`}
                    value={u.role}
                    disabled={setRole.isPending}
                    onChange={(e) => change(u, e.target.value as UserRole)}
                    style={{ width: 'auto' }}
                  >
                    {targets.map((t) => (
                      <option key={t} value={t}>
                        {t}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="badge" aria-label={`Role for ${u.name}`}>
                    {u.role}
                    {u.role === 'root' ? ' 🔒' : ''}
                  </span>
                )}
                {canDelete(u) && (
                  <button
                    className="danger"
                    aria-label={`Delete ${u.name}`}
                    disabled={deleteUser.isPending}
                    onClick={() => remove(u)}
                  >
                    Delete
                  </button>
                )}
              </div>
            </div>
          )
        })}
      </section>
    </div>
  )
}
