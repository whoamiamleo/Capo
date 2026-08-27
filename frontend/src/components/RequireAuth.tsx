import { Navigate, Outlet } from 'react-router-dom'
import { useMe } from '../hooks/auth'
import { AppLayout } from './AppLayout'
import { Spinner } from './ui'

/** Gate for authenticated routes: redirects to /login when not signed in. */
export function RequireAuth() {
  const me = useMe()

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
      <Outlet />
    </AppLayout>
  )
}
