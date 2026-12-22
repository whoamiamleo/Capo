import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { auth } from '../api/endpoints'
import { useResendVerification } from '../hooks/auth'
import { Spinner } from '../components/ui'

type VerifyState = 'form' | 'verifying' | 'success' | 'rejected' | 'error'

/**
 * Landing page for the emailed verification link (/verify?token=…).
 *
 * Verifying asks for the password chosen at registration, and the server checks
 * it. A link alone only proves someone can read the inbox, so without the
 * password an attacker could register the owner's address with a password of
 * their own and wait for the owner to click. Nothing is sent on page load: the
 * request happens when the form is submitted.
 *
 * The token is read once and then removed from the address bar, so it does not
 * linger in browser history. Outcomes:
 *   - success (2xx)                     → verified, link to sign in
 *   - rejected (4xx)                    → generic "invalid, expired or wrong
 *                                         password" (non-enumerating); the form
 *                                         stays, plus a resend path for a new link
 *   - transient (5xx, network, timeout) → generic error; the form stays to retry
 */
export function VerifyEmailPage() {
  const [params, setParams] = useSearchParams()
  const [token] = useState(() => params.get('token') ?? '')
  const resend = useResendVerification()
  const [password, setPassword] = useState('')
  const [email, setEmail] = useState('')
  const [state, setState] = useState<VerifyState>('form')

  useEffect(() => {
    if (params.has('token')) setParams({}, { replace: true })
  }, [params, setParams])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!password) return
    setState('verifying')
    try {
      await auth.verifyEmail(token, password)
      setState('success')
    } catch (err) {
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        setState('rejected')
      } else {
        setState('error')
      }
    }
  }

  const submitResend = (e: React.FormEvent) => {
    e.preventDefault()
    const addr = email.trim()
    if (addr) resend.mutate(addr)
  }

  if (!token) {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Verify email</h1>
        <div className="stack">
          <p className="error">This verification link is missing its token.</p>
          <p className="muted">
            <Link to="/login">Go to sign in</Link>
          </p>
        </div>
      </div>
    )
  }

  if (state === 'success') {
    return (
      <div className="center-card">
        <h1 style={{ marginTop: 0 }}>Verify email</h1>
        <div className="stack">
          <p>Your email is verified. You can now sign in.</p>
          <Link className="primary" to="/login" role="button">
            Go to sign in
          </Link>
        </div>
      </div>
    )
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0 }}>Verify email</h1>
      <div className="stack">
        {state === 'rejected' && (
          <p className="error" role="alert">
            This link is invalid or has expired, or the password is not the one chosen
            when the account was registered.
          </p>
        )}
        {state === 'error' && (
          <p className="error" role="alert">
            We couldn’t verify your email right now. This looks like a temporary
            problem, so please try again.
          </p>
        )}
        <form className="stack" onSubmit={submit}>
          <p className="muted">
            Enter the password you chose when you registered to activate your account.
            If you did not register, ignore this page.
          </p>
          <label htmlFor="verify-password">Password</label>
          <input
            id="verify-password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
          <button className="primary" type="submit" disabled={state === 'verifying' || !password}>
            {state === 'verifying' ? 'Verifying…' : 'Verify email'}
          </button>
          {state === 'verifying' && <Spinner label="Verifying…" />}
        </form>

        {state === 'rejected' &&
          (resend.isSuccess ? (
            <p className="muted">
              If an unverified account exists for that address, a new verification email
              has been sent.
            </p>
          ) : (
            <form className="stack" onSubmit={submitResend}>
              <label htmlFor="resend-email">Request a new link</label>
              <input
                id="resend-email"
                type="email"
                value={email}
                placeholder="you@example.com"
                onChange={(e) => setEmail(e.target.value)}
                required
              />
              <button
                className="primary"
                type="submit"
                disabled={resend.isPending || !email.trim()}
              >
                {resend.isPending ? 'Sending…' : 'Resend verification'}
              </button>
            </form>
          ))}
        <p className="muted">
          <Link to="/login">Sign in</Link> if your account is already verified.
        </p>
      </div>
    </div>
  )
}
