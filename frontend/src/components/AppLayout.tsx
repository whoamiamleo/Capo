import { Link, useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { useLogout } from '../hooks/auth'
import { useInstanceConfig } from '../hooks/data'
import type { User } from '../api/types'
import { ThemeToggle } from './ThemeToggle'

export function AppLayout({ user, children }: { user: User; children: ReactNode }) {
  const navigate = useNavigate()
  const logout = useLogout()
  const company = useInstanceConfig().data?.company
  const isInstanceAdmin = user.role === 'root' || user.role === 'admin'
  const isRoot = user.role === 'root'

  return (
    <>
      <header className="app-header">
        {/* Product identity (left): the name, then the tagline as a quieter
            second voice separated by a rule rather than punctuation. */}
        <div className="brand">
          <span>Capo</span>
          <span className="tagline">Every crew needs a Capo 🤌</span>
        </div>
        <div className="user">
          {/* Whose deployment this is — distinct from the product branding. */}
          {company && (
            <span className="company" title="Instance company">
              {company}
            </span>
          )}
          <Link to="/engagements" className="muted">
            Engagements
          </Link>
          {isInstanceAdmin && (
            <Link to="/users" className="muted">
              Users
            </Link>
          )}
          {isRoot && (
            <Link to="/settings" className="muted">
              Settings
            </Link>
          )}
          {isRoot && (
            <Link to="/audit" className="muted">
              Audit
            </Link>
          )}
          <Link to="/account" className="whoami" title="Your account">
            {user.name} <span className="muted">({user.role})</span>
          </Link>
          <ThemeToggle />
          <button
            onClick={() =>
              logout.mutate(undefined, { onSuccess: () => navigate('/login') })
            }
            disabled={logout.isPending}
          >
            Log out
          </button>
        </div>
      </header>
      <main className="container">{children}</main>
    </>
  )
}
