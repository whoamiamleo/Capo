import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { RegisterPage } from './RegisterPage'
import { PASSWORD_RULE } from '../lib/password'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

describe('RegisterPage — verification-pending flow', () => {
  it('shows "check your email" and does NOT auto-login after registering', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'no' } },
      {
        method: 'POST',
        url: '/api/v1/auth/register',
        status: 201,
        json: { ...fixtures.user, is_verified: false },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<RegisterPage />, { route: '/register' })

    await user.type(screen.getByLabelText('Name'), 'Bob')
    await user.type(screen.getByLabelText('Email'), 'bob@crew.internal')
    await user.type(screen.getByLabelText('Password'), 'a-strong-password-123')
    await user.click(screen.getByRole('button', { name: /create account/i }))

    // Verification-pending state, address echoed.
    expect(await screen.findByRole('heading', { name: /check your email/i })).toBeInTheDocument()
    expect(screen.getByText('bob@crew.internal')).toBeInTheDocument()

    // Crucially, registration did NOT log the user in.
    const loggedIn = fetchMock.mock.calls.some(([url]) => String(url).endsWith('/auth/login'))
    expect(loggedIn).toBe(false)
  })

  it('can resend the verification email from the pending state', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'no' } },
      {
        method: 'POST',
        url: '/api/v1/auth/register',
        status: 201,
        json: { ...fixtures.user, is_verified: false },
      },
      {
        method: 'POST',
        url: '/api/v1/auth/resend-verification',
        json: { detail: 'If an unverified account exists, a verification email has been sent.' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<RegisterPage />, { route: '/register' })

    await user.type(screen.getByLabelText('Name'), 'Bob')
    await user.type(screen.getByLabelText('Email'), 'bob@crew.internal')
    await user.type(screen.getByLabelText('Password'), 'a-strong-password-123')
    await user.click(screen.getByRole('button', { name: /create account/i }))

    await user.click(await screen.findByRole('button', { name: /resend verification email/i }))
    await waitFor(() => {
      const resent = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith('/auth/resend-verification'),
      )
      expect(resent).toBeTruthy()
      expect(JSON.parse((resent![1] as RequestInit).body as string)).toEqual({
        email: 'bob@crew.internal',
      })
    })
  })

  it('describes the password rule the same way as every other password form', async () => {
    installFetchMock([{ method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'no' } }])
    renderWithProviders(<RegisterPage />, { route: '/register' })
    expect(await screen.findByText(PASSWORD_RULE)).toBeInTheDocument()
  })
})
