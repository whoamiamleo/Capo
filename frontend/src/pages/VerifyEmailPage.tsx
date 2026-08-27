import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ApiError } from '../api/client'
import { auth } from '../api/endpoints'
import { useResendVerification } from '../hooks/auth'
import { Spinner } from '../components/ui'

type VerifyState = 'verifying' | 'success' | 'dead' | 'error'

/**
 * Public landing page for the emailed verification link (/verify?token=…).
 *
 * Verification is driven by the component's OWN state (not a react-query mutation)
 * on purpose: under React StrictMode the app is mounted, unmounted, and remounted,
 * which tears down and recreates a mutation observer — orphaning an in-flight
 * request so the response lands on the discarded observer while the live one stays
 * "pending" forever (the real cause of the infinite "Verifying…" on a live 4xx).
 * A plain useState machine lives in the fiber and survives that remount, so the
 * request's result always resolves the UI. Outcomes:
 *   - success (2xx)                     → verified, link to sign in
 *   - dead link (4xx)                   → generic "invalid or already used" (non-
 *                                         enumerating) + a resend path for a new link
 *   - transient (5xx, network, timeout) → generic error + a Retry button; we do NOT
 *                                         claim the link is invalid here
 * The spinner shows only while a single attempt is in flight, so it always settles.
 */
export function VerifyEmailPage() {
  const [params] = useSearchParams()
  const token = params.get('token') ?? ''
  const resend = useResendVerification()
  const [email, setEmail] = useState('')
  const [state, setState] = useState<VerifyState>('verifying')
  // Fire once per token; survives StrictMode's double-invoke and re-renders.
  const startedFor = useRef<string | null>(null)

  const runVerify = useCallback(async (t: string) => {
    setState('verifying')
    try {
      await auth.verifyEmail(t)
      setState('success')
    } catch (err) {
      // A 4xx means the link is dead/used (nothing to retry). Anything else —
      // 5xx, a rejected fetch (offline/DNS/reset), a timeout — is transient.
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
        setState('dead')
      } else {
        setState('error')
      }
    }
  }, [])

  useEffect(() => {
    if (!token) return
    if (startedFor.current === token) return
    startedFor.current = token
    void runVerify(token)
  }, [token, runVerify])

  const submitResend = (e: React.FormEvent) => {
    e.preventDefault()
    const addr = email.trim()
    if (addr) resend.mutate(addr)
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0 }}>Verify email</h1>

      {!token ? (
        <div className="stack">
          <p className="error">This verification link is missing its token.</p>
          <p className="muted">
            <Link to="/login">Go to sign in</Link>
          </p>
        </div>
      ) : state === 'verifying' ? (
        <Spinner label="Verifying…" />
      ) : state === 'success' ? (
        <div className="stack">
          <p>Your email is verified. You can now sign in.</p>
          <Link className="primary" to="/login" role="button">
            Go to sign in
          </Link>
        </div>
      ) : state === 'error' ? (
        // Transient / unexpected — do NOT claim the link is invalid; offer a retry.
        <div className="stack">
          <p className="error" role="alert">
            We couldn’t verify your email right now.
          </p>
          <p className="muted">This looks like a temporary problem — please try again.</p>
          <button className="primary" onClick={() => runVerify(token)}>
            Retry
          </button>
        </div>
      ) : (
        // Dead link (4xx invalid / expired / already used) — generic + resend path.
        <div className="stack">
          <p className="error" role="alert">
            This verification link is invalid or has already been used.
          </p>
          {resend.isSuccess ? (
            <p className="muted">
              If an unverified account exists for that address, a new verification
              email has been sent.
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
          )}
          <p className="muted">
            <Link to="/login">Sign in</Link> if your account is already verified.
          </p>
        </div>
      )}
    </div>
  )
}
