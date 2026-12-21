import { useState } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useMe, useRegister, useResendVerification } from '../hooks/auth'
import { ErrorBanner } from '../components/ui'
import { PASSWORD_RULE } from '../lib/password'

export function RegisterPage() {
  const me = useMe()
  const register = useRegister()
  const resend = useResendVerification()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [registered, setRegistered] = useState(false)

  if (me.data) return <Navigate to="/engagements" replace />

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    // Registration creates a DISABLED account and emails a verification link — it
    // does NOT sign you in. Show the check-your-email state on success.
    register.mutate(
      { name, email, password },
      { onSuccess: () => setRegistered(true) },
    )
  }

  if (registered) {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Check your email</h1>
        {/* Deliberately hedged, and shown for every outcome. The server answers a
            taken address exactly like a free one, so this copy must be true of
            both — claiming "we sent you a link" would re-leak, from the UI, the
            thing the API just refused to say. */}
        <p className="muted">
          If <strong>{email}</strong> can be registered, a verification link is on
          its way. Click it to activate your account, then sign in. The link
          expires in 24 hours.
        </p>
        <p className="muted" style={{ fontSize: 13 }}>
          Already had an account with that address? We have let its owner know
          someone tried to register with it, and nothing has changed.
        </p>
        <div className="stack">
          <button
            type="button"
            disabled={resend.isPending || resend.isSuccess}
            onClick={() => resend.mutate(email)}
          >
            {resend.isSuccess ? 'Verification email sent' : 'Resend verification email'}
          </button>
          <p className="muted" style={{ marginBottom: 0 }}>
            <Link to="/login">Back to sign in</Link>
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0 }}>Create account</h1>
      <form className="stack" onSubmit={submit}>
        <div>
          <label htmlFor="name">Name</label>
          <input id="name" value={name} onChange={(e) => setName(e.target.value)} required />
        </div>
        <div>
          <label htmlFor="email">Email</label>
          <input
            id="email"
            type="email"
            autoComplete="username"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            required
          />
          <small className="muted">Use your organization email address.</small>
        </div>
        <div>
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete="new-password"
            minLength={12}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <small className="muted">{PASSWORD_RULE}</small>
        </div>
        <ErrorBanner error={register.error} />
        <button className="primary" type="submit" disabled={register.isPending}>
          {register.isPending ? 'Creating…' : 'Create account'}
        </button>
      </form>
      <p className="muted" style={{ marginBottom: 0 }}>
        Have an account? <Link to="/login">Sign in</Link>
      </p>
    </div>
  )
}
