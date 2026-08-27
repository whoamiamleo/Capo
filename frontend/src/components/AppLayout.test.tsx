import { screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { AppLayout } from './AppLayout'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

describe('AppLayout branding', () => {
  it('renders the product branding with mixed font weights and a distinct company', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/instance', json: { company: 'MAFIAsec Ops' } },
    ])
    renderWithProviders(
      <AppLayout user={fixtures.user}>
        <div>content</div>
      </AppLayout>,
    )

    // The product is "Capo" — no vendor attribution in the identity.
    expect(screen.getByText('Capo')).toBeInTheDocument()
    expect(screen.getByText(/Every crew needs a Capo/)).toBeInTheDocument()
    expect(screen.queryByText(/MAFIAsec —/)).toBeNull()

    // Instance company shows as a distinct element from the product branding.
    const company = await screen.findByText('MAFIAsec Ops')
    expect(company).toBeInTheDocument()
    expect(company).not.toBe(screen.getByText('Capo'))
  })

  it('handles a null instance company gracefully (branding still shows)', () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
    ])
    renderWithProviders(
      <AppLayout user={fixtures.user}>
        <div>content</div>
      </AppLayout>,
    )

    expect(screen.getByText('Capo')).toBeInTheDocument()
    expect(screen.getByText(/Every crew needs a Capo/)).toBeInTheDocument()
    expect(screen.queryByText('MAFIAsec Ops')).toBeNull()
  })
})

describe('AppLayout nav — Settings is root-only', () => {
  const renderAs = (role: 'root' | 'admin' | 'consultant') => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
    ])
    return renderWithProviders(
      <AppLayout user={{ ...fixtures.user, role }}>
        <div>content</div>
      </AppLayout>,
    )
  }

  it('shows the Settings and Audit links to root', () => {
    renderAs('root')
    expect(screen.getByRole('link', { name: 'Settings' })).toHaveAttribute('href', '/settings')
    expect(screen.getByRole('link', { name: 'Audit' })).toHaveAttribute('href', '/audit')
  })

  it('hides the Settings and Audit links from admins (root-only)', () => {
    renderAs('admin')
    expect(screen.queryByRole('link', { name: 'Settings' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Audit' })).toBeNull()
    // Admins still get the Users link — Settings/Audit are strictly above admin.
    expect(screen.getByRole('link', { name: 'Users' })).toBeInTheDocument()
  })

  it('hides the Settings and Audit links from consultants', () => {
    renderAs('consultant')
    expect(screen.queryByRole('link', { name: 'Settings' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Audit' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Users' })).toBeNull()
  })
})
