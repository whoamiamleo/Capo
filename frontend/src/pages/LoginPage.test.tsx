import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { AppRoutes } from '../App'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

describe('Login flow', () => {
  it('renders the branded title and tagline', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'x' } },
    ])
    renderWithProviders(<AppRoutes />, { route: '/login' })
    expect(await screen.findByRole('heading', { name: 'Capo' })).toBeInTheDocument()
    expect(screen.getByText('Every crew needs a Capo 🤌')).toBeInTheDocument()
  })

  it('shows a generic error on bad credentials', async () => {
    const user = userEvent.setup()
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'x' } },
      {
        method: 'POST',
        url: '/api/v1/auth/login',
        status: 401,
        json: { detail: 'Invalid email or password' },
      },
    ])
    renderWithProviders(<AppRoutes />, { route: '/login' })

    await user.type(await screen.findByLabelText('Email'), 'a@example.com')
    await user.type(screen.getByLabelText('Password'), 'wrong-password-123')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    expect(await screen.findByText('Invalid email or password')).toBeInTheDocument()
  })

  it('logs in, lands on the engagement list, and stores no token in localStorage', async () => {
    const user = userEvent.setup()
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', status: 401, json: { detail: 'x' } },
      { method: 'POST', url: '/api/v1/auth/login', json: fixtures.user },
      { method: 'GET', url: '/api/v1/engagements', json: [fixtures.engagement] },
    ])
    renderWithProviders(<AppRoutes />, { route: '/login' })

    await user.type(await screen.findByLabelText('Email'), 'alice@example.com')
    await user.type(screen.getByLabelText('Password'), 'correct-horse-battery')
    await user.click(screen.getByRole('button', { name: /sign in/i }))

    // Navigated into the authenticated area.
    expect(await screen.findByRole('heading', { name: 'Engagements' })).toBeInTheDocument()
    expect(await screen.findByText('AcmeCorp')).toBeInTheDocument()
    // The JWT lives only in the httpOnly cookie — nothing in web storage.
    expect(localStorage.length).toBe(0)
    expect(sessionStorage.length).toBe(0)
  })
})
