import { StrictMode } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { VerifyEmailPage } from './VerifyEmailPage'
import { installFetchMock } from '../test/mockFetch'

function Where() {
  const loc = useLocation()
  return <div data-testid="where">{loc.pathname + loc.search}</div>
}

// Render the way the real app does, inside <StrictMode> (main.tsx).
const mountAt = (route: string) => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={[route]}>
          <Routes>
            <Route
              path="/verify"
              element={
                <>
                  <VerifyEmailPage />
                  <Where />
                </>
              }
            />
            <Route path="/login" element={<div>SIGN IN</div>} />
          </Routes>
        </MemoryRouter>
      </QueryClientProvider>
    </StrictMode>,
  )
}

const typePasswordAndSubmit = async (pw = 'correct-horse-battery-staple') => {
  const user = userEvent.setup()
  await user.type(screen.getByLabelText('Password'), pw)
  await user.click(screen.getByRole('button', { name: /verify email/i }))
  return user
}

describe('VerifyEmailPage', () => {
  it('sends nothing on load and asks for the registration password', async () => {
    const fetchMock = installFetchMock([])
    mountAt('/verify?token=good-token')
    expect(screen.getByLabelText('Password')).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('removes the token from the address bar but still uses it', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', json: { detail: 'ok' } },
    ])
    mountAt('/verify?token=good-token')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/verify'))
    await typePasswordAndSubmit()
    expect(await screen.findByText(/your email is verified/i)).toBeInTheDocument()
    const [, init] = fetchMock.mock.calls[0]
    expect(JSON.parse(String(init?.body))).toEqual({
      token: 'good-token',
      password: 'correct-horse-battery-staple',
    })
  })

  it('verifies and offers sign-in', async () => {
    installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', json: { detail: 'ok' } },
    ])
    mountAt('/verify?token=good-token')
    await typePasswordAndSubmit()
    expect(await screen.findByText(/your email is verified/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /go to sign in/i })).toBeInTheDocument()
  })

  it('on a 4xx keeps the form for another try and offers a resend', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', status: 400, json: { detail: 'no' } },
      { method: 'POST', url: '/api/v1/auth/resend-verification', json: { detail: 'sent' } },
    ])
    mountAt('/verify?token=bad-token')
    const user = await typePasswordAndSubmit()
    expect(await screen.findByRole('alert')).toHaveTextContent(/invalid or has expired/i)
    expect(screen.getByLabelText('Password')).toBeInTheDocument()

    await user.type(screen.getByLabelText(/request a new link/i), 'me@example.com')
    await user.click(screen.getByRole('button', { name: /resend verification/i }))
    expect(await screen.findByText(/a new verification email has been sent/i)).toBeInTheDocument()
    const resend = fetchMock.mock.calls.find(([u]) => String(u).includes('resend-verification'))
    expect(JSON.parse(String(resend?.[1]?.body))).toEqual({ email: 'me@example.com' })
  })

  it('on a 5xx says the problem is temporary and lets the user retry', async () => {
    installFetchMock([
      { method: 'POST', url: '/api/v1/auth/verify-email', status: 503, json: { detail: 'down' } },
    ])
    mountAt('/verify?token=good-token')
    await typePasswordAndSubmit()
    expect(await screen.findByRole('alert')).toHaveTextContent(/temporary problem/i)
    expect(screen.getByRole('button', { name: /verify email/i })).toBeEnabled()
  })

  it('on a network failure says the problem is temporary', async () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
    mountAt('/verify?token=good-token')
    await typePasswordAndSubmit()
    expect(await screen.findByRole('alert')).toHaveTextContent(/temporary problem/i)
  })

  it('handles a missing token without calling the API', async () => {
    const fetchMock = installFetchMock([])
    mountAt('/verify')
    expect(screen.getByText(/missing its token/i)).toBeInTheDocument()
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
