import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useConfirmPasswordReset } from '../hooks/auth'
import { ErrorBanner } from '../components/ui'
import { PASSWORD_RULE } from '../lib/password'

/**
 * Landing page for the emailed reset link (/reset-password?token=…).
 *
 * Unlike the verification page this fires nothing on mount, so it needs none of
 * that page's StrictMode gymnastics: the request happens when the user submits the
 * form. The server is the authority on the token and on the password policy — the
 * confirm check here is only to catch a typo before a round trip, and the rule text
 * only tells the user what the server will enforce.
 */
export function ResetPasswordPage() {
  const [params, setParams] = useSearchParams()
  // Read the token once, then take it out of the address bar so a working reset
  // link does not sit in browser history.
  const [token] = useState(() => params.get('token') ?? '')
  useEffect(() => {
    if (params.has('token')) setParams({}, { replace: true })
  }, [params, setParams])
  const confirm = useConfirmPasswordReset()

  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [done, setDone] = useState(false)
  const [mismatch, setMismatch] = useState(false)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    if (password !== repeat) {
      setMismatch(true)
      return
    }
    setMismatch(false)
    confirm.mutate({ token, new_password: password }, { onSuccess: () => setDone(true) })
  }

  if (!token) {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Reset link incomplete</h1>
        <p className="muted">
          This link is missing its token. Request a new one and use the most recent
          email.
        </p>
        <Link to="/forgot-password">Request a new link</Link>
      </div>
    )
  }

  if (done) {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Password updated</h1>
        <p className="muted">
          Your password has been changed and every existing session has been signed
          out. Sign in with your new password.
        </p>
        <Link to="/login">Go to sign in</Link>
      </div>
    )
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0, marginBottom: 4 }}>Set a new password</h1>
      <form className="stack" onSubmit={submit}>
        <div>
          <label htmlFor="password">New password</label>
          <input
            id="password"
            type="password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <small className="muted">{PASSWORD_RULE}</small>
        </div>
        <div>
          <label htmlFor="repeat">Confirm new password</label>
          <input
            id="repeat"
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
        <ErrorBanner error={confirm.error} />
        <button className="primary" type="submit" disabled={confirm.isPending}>
          {confirm.isPending ? 'Saving…' : 'Set new password'}
        </button>
      </form>
      <p className="muted" style={{ fontSize: 13 }}>
        Link expired or already used? <Link to="/forgot-password">Request a new one</Link>
      </p>
    </div>
  )
}
