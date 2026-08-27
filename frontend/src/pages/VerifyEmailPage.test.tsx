import { StrictMode } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { VerifyEmailPage } from './VerifyEmailPage'
import { installFetchMock } from '../test/mockFetch'
import { renderWithProviders } from '../test/utils'

const mountAt = (route: string) =>
  renderWithProviders(
    <Routes>
      <Route path="/verify" element={<VerifyEmailPage />} />
      <Route path="/login" element={<div>SIGN IN</div>} />
    </Routes>,
    { route },
  )

// Render the way the real app does — inside <StrictMode> (main.tsx) — so the
// mount→unmount→remount cycle is exercised. This is what the plain
// renderWithProviders harness omits, which is why the live 4xx hang slipped past.
const mountStrictAt = (route: string) => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[route]}>
          <Routes>
            <Route path="/verify" element={<VerifyEmailPage />} />
            <Route path="/login" element={<div>SIGN IN</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </StrictMode>,
  )
}

// A 400 that resolves after a real macrotask delay, like a network round-trip.
const installDelayed = (status: number) =>
  vi.stubGlobal(
    'fetch',
    vi.fn(
      () =>
        new Promise((resolve) =>
          setTimeout(
            () =>
              resolve(
                new Response(JSON.stringify({ detail: 'Invalid or expired verification link' }), {
                  status,
                  headers: { 'Content-Type': 'application/json' },
                }),
              ),
            15,
          ),
        ),
    ),
  )

// The loading state is a role="status" with the "Verifying…" label.
const spinnerGone = () =>
  waitFor(() => expect(screen.queryByText('Verifying…')).toBeNull())

describe('VerifyEmailPage', () => {
  it('verifies a valid token and offers sign-in', async () => {
    installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', json: { detail: 'Email verified.' } },
    ])
    mountAt('/verify?token=good-token')
    expect(await screen.findByText(/your email is verified/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /go to sign in/i })).toBeInTheDocument()
    await spinnerGone()
  })

  it('shows a dead-link error (not a spinner) for an invalid/expired/used token', async () => {
    installFetchMock([
      {
        method: 'POST',
        url: '/api/v1/auth/verify-email',
        status: 400,
        json: { detail: 'Invalid or expired verification link' },
      },
    ])
    mountAt('/verify?token=bad-token')
    expect(await screen.findByText(/invalid or has already been used/i)).toBeInTheDocument()
    // Offers a resend path, and is NOT stuck loading.
    expect(screen.getByRole('button', { name: /resend verification/i })).toBeInTheDocument()
    await spinnerGone()
  })

  it('offers a working resend from the dead-link error state', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', status: 400, json: { detail: 'x' } },
      {
        method: 'POST',
        url: '/api/v1/auth/resend-verification',
        json: { detail: 'If an unverified account exists…' },
      },
    ])
    const user = userEvent.setup()
    mountAt('/verify?token=bad-token')
    await screen.findByText(/invalid or has already been used/i)

    await user.type(screen.getByLabelText('Request a new link'), 'leo@crew.internal')
    await user.click(screen.getByRole('button', { name: /resend verification/i }))

    await waitFor(() => {
      const posted = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith('/auth/resend-verification'),
      )
      expect(posted).toBeTruthy()
      expect(JSON.parse((posted![1] as RequestInit).body as string)).toEqual({
        email: 'leo@crew.internal',
      })
    })
    expect(await screen.findByText(/a new verification email has been sent/i)).toBeInTheDocument()
  })

  it('shows a transient error with Retry (not a spinner) on a 5xx', async () => {
    installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', status: 500, json: { detail: 'boom' } },
    ])
    mountAt('/verify?token=any-token')
    expect(await screen.findByText(/couldn’t verify your email right now/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
    // A 5xx must NOT be reported as an invalid link.
    expect(screen.queryByText(/invalid or has already been used/i)).toBeNull()
    await spinnerGone()
  })

  it('shows a transient error with Retry (not a spinner) on a network failure', async () => {
    // fetch rejects outright (offline / DNS / connection reset).
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')))
    mountAt('/verify?token=any-token')
    expect(await screen.findByText(/couldn’t verify your email right now/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
    await spinnerGone()
  })

  it('recovers when Retry succeeds after a transient failure', async () => {
    // First call 500, second call succeeds.
    let calls = 0
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        calls += 1
        const ok = calls > 1
        return new Response(JSON.stringify({ detail: ok ? 'Email verified.' : 'boom' }), {
          status: ok ? 200 : 500,
          headers: { 'Content-Type': 'application/json' },
        })
      }),
    )
    const user = userEvent.setup()
    mountAt('/verify?token=any-token')
    await screen.findByText(/couldn’t verify your email right now/i)

    await user.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByText(/your email is verified/i)).toBeInTheDocument()
  })

  it('does NOT hang on a live-style delayed 4xx under StrictMode (regression)', async () => {
    // Reproduces the real hang: StrictMode remount + an async 4xx. Against the old
    // useMutation-in-effect code the spinner never cleared (this timed out); the
    // local-state machine settles it to the dead-link error.
    installDelayed(400)
    mountStrictAt('/verify?token=used-token')
    // Spinner must clear...
    await waitFor(() => expect(screen.queryByText('Verifying…')).toBeNull(), { timeout: 3000 })
    // ...and land on the dead-link error with a resend path (not a blank/limbo state).
    expect(screen.getByText(/invalid or has already been used/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /resend verification/i })).toBeInTheDocument()
  })

  it('renders SUCCESS under StrictMode with a delayed 2xx', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        () =>
          new Promise((resolve) =>
            setTimeout(
              () =>
                resolve(
                  new Response(JSON.stringify({ detail: 'Email verified.' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                  }),
                ),
              15,
            ),
          ),
      ),
    )
    mountStrictAt('/verify?token=fresh')
    expect(await screen.findByText(/your email is verified/i)).toBeInTheDocument()
    expect(screen.queryByText('Verifying…')).toBeNull()
  })

  it('handles a missing token without calling the API', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', json: { detail: 'x' } },
    ])
    mountAt('/verify')
    expect(await screen.findByText(/missing its token/i)).toBeInTheDocument()
    // No spinner, no API call.
    expect(screen.queryByText('Verifying…')).toBeNull()
    const called = fetchMock.mock.calls.some(([url]) => String(url).endsWith('/auth/verify-email'))
    expect(called).toBe(false)
  })
})
