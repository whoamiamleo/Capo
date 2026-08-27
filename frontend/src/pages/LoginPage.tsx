import { useState } from 'react'
import { Link, Navigate, useNavigate } from 'react-router-dom'
import { useLogin, useMe } from '../hooks/auth'
import { ErrorBanner } from '../components/ui'

export function LoginPage() {
  const navigate = useNavigate()
  const me = useMe()
  const login = useLogin()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')

  if (me.data) return <Navigate to="/engagements" replace />

  const submit = (e: React.FormEvent) => {
    e.preventDefault()
    login.mutate({ email, password }, { onSuccess: () => navigate('/engagements') })
  }

  return (
    <div className="center-card">
      <h1 style={{ marginTop: 0, marginBottom: 4 }}>Capo</h1>
      <p className="muted" style={{ marginTop: 0 }}>Every crew needs a Capo 🤌</p>
      <form className="stack" onSubmit={submit}>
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
        </div>
        <div>
          <label htmlFor="password">Password</label>
          <input
            id="password"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </div>
        <ErrorBanner error={login.error} />
        <button className="primary" type="submit" disabled={login.isPending}>
          {login.isPending ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
      <p className="muted" style={{ marginBottom: 0 }}>
        <Link to="/forgot-password">Forgot password?</Link>
      </p>
      <p className="muted" style={{ marginBottom: 0 }}>
        No account? <Link to="/register">Register</Link>
      </p>
    </div>
  )
}
