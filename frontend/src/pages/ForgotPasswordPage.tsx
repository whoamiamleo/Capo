import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useRequestPasswordReset } from '../hooks/auth'
import { ErrorBanner } from '../components/ui'

/**
 * Ask for a reset link (/forgot-password).
 *
 * The confirmation is deliberately non-committal and is shown for EVERY submitted
 * address, because the server answers identically either way. Saying "we sent it"
 * for a real address and "no such account" for a typo would hand an attacker a
 * list of who banks here — the whole point of the endpoint's generic response is
 * lost if the UI helpfully interprets it.
 */
export function ForgotPasswordPage() {
  const request = useRequestPasswordReset()
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState(false)

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    request.mutate(email, { onSuccess: () => setSent(true) })
  }

  if (sent) {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Check your email</h1>
        <p className="muted">
          If an account exists for <strong>{email}</strong>, a password reset link is
          on its way. It expires in one hour and can only be used once.
        </p>
        <p className="muted" style={{ fontSize: 13 }}>
          Nothing arrived? Check the address and try again, or ask an administrator.
        </p>
        <Link to="/login">← Back to sign in</Link>
      </div>
    )
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0, marginBottom: 4 }}>Reset your password</h1>
      <p className="muted" style={{ marginTop: 0 }}>
        Enter your email and we will send you a link to set a new password.
      </p>
      <form className="stack" onSubmit={submit}>
        <div>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <ErrorBanner error={request.error} />
        <button className="primary" type="submit" disabled={request.isPending}>
          {request.isPending ? 'Sending…' : 'Send reset link'}
        </button>
      </form>
      <p className="muted" style={{ fontSize: 13 }}>
        <Link to="/login">← Back to sign in</Link>
      </p>
    </div>
  )
}
