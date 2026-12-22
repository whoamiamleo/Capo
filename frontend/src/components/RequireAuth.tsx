import { Navigate, Outlet, useLocation } from 'react-router-dom'
import { useMe } from '../hooks/auth'
import { AppLayout } from './AppLayout'
import { ErrorBoundary } from './ErrorBoundary'
import { Spinner } from './ui'

/** Gate for authenticated routes: redirects to /login when not signed in. */
export function RequireAuth() {
  const me = useMe()
  const location = useLocation()

  if (me.isLoading) {
    return (
      <main className="container">
        <Spinner label="Checking session…" />
      </main>
    )
  }
  if (!me.data) {
    return <Navigate to="/login" replace />
  }
  return (
    <AppLayout user={me.data}>
      {/* Keyed by path: a screen that failed is retried on navigation, and the
          header stays usable meanwhile. */}
      <ErrorBoundary key={location.pathname}>
        <Outlet />
      </ErrorBoundary>
    </AppLayout>
  )
}
