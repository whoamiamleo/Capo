import { useState } from 'react'
import { useMe, useChangePassword } from '../hooks/auth'
import { ErrorBanner, Spinner } from '../components/ui'
import { PASSWORD_RULE } from '../lib/password'

/**
 * The signed-in user's own account (/account).
 *
 * Distinct from /settings, which is the root-only INSTANCE configuration. This is
 * every user's own page, which is why changing your password lives here rather
 * than behind an admin gate.
 */
export function AccountPage() {
  const me = useMe()
  const change = useChangePassword()

  const [current, setCurrent] = useState('')
  const [next, setNext] = useState('')
  const [repeat, setRepeat] = useState('')
  const [mismatch, setMismatch] = useState(false)
  const [done, setDone] = useState(false)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    setDone(false)
    if (next !== repeat) {
      setMismatch(true)
      return
    }
    setMismatch(false)
    change.mutate(
      { current_password: current, new_password: next },
      {
        onSuccess: () => {
          setDone(true)
          // Never leave the old or new secret sitting in component state once the
          // server has them.
          setCurrent('')
          setNext('')
          setRepeat('')
        },
      },
    )
  }

  if (me.isLoading) return <Spinner label="Loading account…" />

  return (
    <div className="stack">
      <h1 style={{ marginBottom: 0 }}>Account</h1>

      <section className="panel stack" aria-label="Profile">
        <div>
          <strong>Signed in as</strong>
          <div className="muted" style={{ fontSize: 13 }}>
            {me.data?.name} ({me.data?.role})
          </div>
        </div>
      </section>

      <section className="panel stack" aria-label="Change password">
        <div>
          <strong>Change password</strong>
          <div className="muted" style={{ fontSize: 13 }}>
            Your current password is required. Changing it signs out every other
            session, so use this if you think someone else has access.
          </div>
        </div>
        <form className="stack" onSubmit={submit} style={{ maxWidth: 420 }}>
          <div>
            <label htmlFor="current-password">Current password</label>
            <input
              id="current-password"
              type="password"
              autoComplete="current-password"
              required
              value={current}
              onChange={(e) => setCurrent(e.target.value)}
            />
          </div>
          <div>
            <label htmlFor="new-password">New password</label>
            <input
              id="new-password"
              type="password"
              autoComplete="new-password"
              required
              value={next}
              onChange={(e) => setNext(e.target.value)}
            />
            <small className="muted">{PASSWORD_RULE}</small>
          </div>
          <div>
            <label htmlFor="repeat-password">Confirm new password</label>
            <input
              id="repeat-password"
              type="password"
              autoComplete="new-password"
              required
              value={repeat}
              onChange={(e) => setRepeat(e.target.value)}
            />
          </div>
          {mismatch && (
            <p className="error" role="alert">
              Those passwords do not match.
            </p>
          )}
          <ErrorBanner error={change.error} />
          {done && (
            <p role="status" className="muted" style={{ fontSize: 13 }}>
              ✓ Password changed. Other sessions have been signed out.
            </p>
          )}
          <div>
            <button className="primary" type="submit" disabled={change.isPending}>
              {change.isPending ? 'Saving…' : 'Change password'}
            </button>
          </div>
        </form>
      </section>
    </div>
  )
}
