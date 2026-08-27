import { Navigate, Outlet } from 'react-router-dom'
import { useMe } from '../hooks/auth'

/**
 * Route guard for root-only screens (instance settings). Nested inside
 * RequireAuth, so the session is already resolved here. Non-root users are
 * redirected away — this is convenience only; the server enforces root on every
 * settings endpoint.
 */
export function RequireRoot() {
  const me = useMe()
  // RequireAuth already resolves the session before this renders in-app, but guard
  // the loading state so the redirect never flashes if mounted standalone.
  if (me.isLoading) return null
  if (me.data?.role !== 'root') {
    return <Navigate to="/engagements" replace />
  }
  return <Outlet />
}
