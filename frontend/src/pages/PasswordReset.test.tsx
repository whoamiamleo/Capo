import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { Route, Routes, useLocation } from 'react-router-dom'
import { AppRoutes } from '../App'
import { ResetPasswordPage } from './ResetPasswordPage'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

const anon = { method: 'GET' as const, url: '/api/v1/auth/me', status: 401, json: { detail: 'x' } }

describe('Forgot password — requesting a link', () => {
  it('is reachable from the login page', async () => {
    installFetchMock([anon])
    renderWithProviders(<AppRoutes />, { route: '/login' })
    expect(await screen.findByRole('link', { name: /Forgot password/i })).toHaveAttribute(
      'href',
      '/forgot-password',
    )
  })

  it('sends the request and confirms without claiming the account exists', async () => {
    const fetchMock = installFetchMock([
      anon,
      {
        method: 'POST',
        url: '/api/v1/auth/password-reset/request',
        json: { detail: 'If an account exists for that address, a password reset link has been sent.' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/forgot-password' })

    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.click(screen.getByRole('button', { name: /Send reset link/i }))

    await waitFor(() => {
      const posted = fetchMock.mock.calls.find(([url, init]) =>
        init?.method === 'POST' && String(url).endsWith('/auth/password-reset/request'),
      )
      expect(posted).toBeTruthy()
      expect(JSON.parse((posted![1] as RequestInit).body as string)).toEqual({
        email: 'alice@example.com',
      })
    })

    // The confirmation is conditional on purpose. The server answers identically
    // for a real address and a typo, so the UI must not resolve the ambiguity.
    expect(await screen.findByText(/If an account exists/i)).toBeInTheDocument()
    expect(screen.queryByText(/we sent you|no account|not found/i)).toBeNull()
  })

  it('shows the same confirmation for an address with no account', async () => {
    // The server cannot tell us, and the UI must not guess.
    installFetchMock([
      anon,
      {
        method: 'POST',
        url: '/api/v1/auth/password-reset/request',
        json: { detail: 'If an account exists for that address, a password reset link has been sent.' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/forgot-password' })
    await user.type(await screen.findByLabelText('Email'), 'nobody@example.com')
    await user.click(screen.getByRole('button', { name: /Send reset link/i }))
    expect(await screen.findByText(/If an account exists/i)).toBeInTheDocument()
  })
})

describe('Reset password — using the emailed link', () => {
  const ok = {
    method: 'POST' as const,
    url: '/api/v1/auth/password-reset/confirm',
    json: { detail: 'Password updated. Sign in with your new password.' },
  }

  it('posts the token from the URL with the new password', async () => {
    const fetchMock = installFetchMock([anon, ok])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/reset-password?token=abc123' })

    await user.type(await screen.findByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphrase')
    await user.click(screen.getByRole('button', { name: /Set new password/i }))

    await waitFor(() => {
      const posted = fetchMock.mock.calls.find(([url, init]) =>
        init?.method === 'POST' && String(url).endsWith('/auth/password-reset/confirm'),
      )
      expect(posted).toBeTruthy()
      expect(JSON.parse((posted![1] as RequestInit).body as string)).toEqual({
        token: 'abc123',
        new_password: 'a-brand-new-passphrase',
      })
    })
    expect(await screen.findByText(/Password updated/i)).toBeInTheDocument()
    expect(screen.getByText(/every existing session has been signed out/i)).toBeInTheDocument()
  })

  it('takes the token out of the address bar', async () => {
    installFetchMock([anon, ok])
    function Where() {
      const loc = useLocation()
      return <div data-testid="where">{loc.pathname + loc.search}</div>
    }
    renderWithProviders(
      <Routes>
        <Route path="/reset-password" element={<><ResetPasswordPage /><Where /></>} />
      </Routes>,
      { route: '/reset-password?token=abc123' },
    )
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/reset-password'))
    expect(screen.getByLabelText('New password')).toBeInTheDocument()
  })

  it('states the password rule the server will enforce', async () => {
    installFetchMock([anon, ok])
    renderWithProviders(<AppRoutes />, { route: '/reset-password?token=abc123' })
    expect(await screen.findByText(/At least 12 characters/i)).toBeInTheDocument()
  })

  it('catches a mistyped confirmation before spending a round trip', async () => {
    const fetchMock = installFetchMock([anon, ok])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/reset-password?token=abc123' })

    await user.type(await screen.findByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphras')
    await user.click(screen.getByRole('button', { name: /Set new password/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/do not match/i)
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).endsWith('/auth/password-reset/confirm')),
    ).toBe(false)
  })

  it('surfaces a dead link without pretending it worked', async () => {
    installFetchMock([
      anon,
      {
        method: 'POST',
        url: '/api/v1/auth/password-reset/confirm',
        status: 400,
        json: { detail: 'Invalid or expired password reset link' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/reset-password?token=stale' })

    await user.type(await screen.findByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphrase')
    await user.click(screen.getByRole('button', { name: /Set new password/i }))

    expect(await screen.findByText(/Invalid or expired/i)).toBeInTheDocument()
    expect(screen.queryByText(/Password updated/i)).toBeNull()
    expect(screen.getByRole('link', { name: /Request a new one/i })).toBeInTheDocument()
  })

  it('says so when the link carries no token, rather than posting an empty one', async () => {
    const fetchMock = installFetchMock([anon, ok])
    renderWithProviders(<AppRoutes />, { route: '/reset-password' })
    expect(await screen.findByText(/missing its token/i)).toBeInTheDocument()
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).endsWith('/auth/password-reset/confirm')),
    ).toBe(false)
  })
})

describe('Account — changing your own password', () => {
  const signedIn = { method: 'GET' as const, url: '/api/v1/auth/me', json: fixtures.user }

  it('requires the current password and posts both', async () => {
    const fetchMock = installFetchMock([
      signedIn,
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
      {
        method: 'POST',
        url: '/api/v1/auth/change-password',
        json: { detail: 'Password changed. Other sessions have been signed out.' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/account' })

    await user.type(await screen.findByLabelText('Current password'), 'the-old-passphrase')
    await user.type(screen.getByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphrase')
    await user.click(screen.getByRole('button', { name: /Change password/i }))

    await waitFor(() => {
      const posted = fetchMock.mock.calls.find(([url, init]) =>
        init?.method === 'POST' && String(url).endsWith('/auth/change-password'),
      )
      expect(posted).toBeTruthy()
      expect(JSON.parse((posted![1] as RequestInit).body as string)).toEqual({
        current_password: 'the-old-passphrase',
        new_password: 'a-brand-new-passphrase',
      })
    })
    expect(await screen.findByRole('status')).toHaveTextContent(/Password changed/i)
  })

  it('surfaces a wrong current password', async () => {
    installFetchMock([
      signedIn,
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
      {
        method: 'POST',
        url: '/api/v1/auth/change-password',
        status: 400,
        json: { detail: 'Current password is incorrect' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/account' })

    await user.type(await screen.findByLabelText('Current password'), 'wrong')
    await user.type(screen.getByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphrase')
    await user.click(screen.getByRole('button', { name: /Change password/i }))

    expect(await screen.findByText(/Current password is incorrect/i)).toBeInTheDocument()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('catches a mistyped confirmation before spending a round trip', async () => {
    const fetchMock = installFetchMock([
      signedIn,
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/account' })

    await user.type(await screen.findByLabelText('Current password'), 'the-old-passphrase')
    await user.type(screen.getByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'different-passphrase')
    await user.click(screen.getByRole('button', { name: /Change password/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/do not match/i)
    expect(
      fetchMock.mock.calls.some(([url]) => String(url).endsWith('/auth/change-password')),
    ).toBe(false)
  })

  it('does not leave the secrets in the form after a successful change', async () => {
    installFetchMock([
      signedIn,
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
      {
        method: 'POST',
        url: '/api/v1/auth/change-password',
        json: { detail: 'Password changed. Other sessions have been signed out.' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: '/account' })

    await user.type(await screen.findByLabelText('Current password'), 'the-old-passphrase')
    await user.type(screen.getByLabelText('New password'), 'a-brand-new-passphrase')
    await user.type(screen.getByLabelText('Confirm new password'), 'a-brand-new-passphrase')
    await user.click(screen.getByRole('button', { name: /Change password/i }))

    await screen.findByRole('status')
    expect(screen.getByLabelText('Current password')).toHaveValue('')
    expect(screen.getByLabelText('New password')).toHaveValue('')
  })
})
