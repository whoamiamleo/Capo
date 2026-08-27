import { Navigate, Outlet } from 'react-router-dom'
import { useMe } from '../hooks/auth'

/**
 * Route guard for instance-admin screens (root or admin). Nested inside
 * RequireAuth, so the session is already resolved here. Non-admins are redirected
 * away — this is convenience only; the server enforces on every endpoint.
 */
export function RequireAdmin() {
  const me = useMe()
  const role = me.data?.role
  if (role !== 'root' && role !== 'admin') {
    return <Navigate to="/engagements" replace />
  }
  return <Outlet />
}
