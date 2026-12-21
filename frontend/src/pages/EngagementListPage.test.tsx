import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { EngagementListPage } from './EngagementListPage'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, ids, renderWithProviders } from '../test/utils'

const lead = fixtures.user // role: 'lead'
const consultant = { ...fixtures.user, role: 'consultant' as const }

describe('EngagementListPage', () => {
  it('lists the user’s engagements', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      { method: 'GET', url: '/api/v1/engagements', json: [fixtures.engagement] },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })
    expect(await screen.findByText('AcmeCorp')).toBeInTheDocument()
    // The stored engagement type is shown on the row (web_app → "Web App").
    expect(screen.getByTestId('engagement-type')).toHaveTextContent('Web App')
  })

  it('renders the engagement status as a labelled 5-state badge (not the raw value)', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      {
        method: 'GET',
        url: '/api/v1/engagements',
        json: [
          { ...fixtures.engagement, id: 'e-plan', client_name: 'AlphaCo', status: 'planning' },
          { ...fixtures.engagement, id: 'e-hold', client_name: 'BetaCo', status: 'on_hold' },
          { ...fixtures.engagement, id: 'e-cxl', client_name: 'GammaCo', status: 'cancelled' },
        ],
      },
    ])
    const { container } = renderWithProviders(<EngagementListPage />, { route: '/engagements' })
    await screen.findByText('AlphaCo')

    // Human labels, not raw enum values, and each state a distinct badge class —
    // the collapse (planning/on_hold/cancelled all grey) is gone.
    expect(screen.getByText('Planning')).toHaveClass('badge', 'not_started')
    expect(screen.getByText('On hold')).toHaveClass('badge', 'in_progress')
    expect(screen.getByText('Cancelled')).toHaveClass('badge', 'blocked')
    const badgeClasses = Array.from(container.querySelectorAll('.badge')).map(
      (b) => b.className,
    )
    expect(new Set(badgeClasses).size).toBe(3) // three distinct styles
  })

  it('offers every engagement type the server accepts', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })
    const select = await screen.findByLabelText('Type')
    const offered = Array.from((select as HTMLSelectElement).options).map((o) => o.value)
    // Mirrors backend models.enums.EngagementType.
    expect(offered.sort()).toEqual(
      [
        'web_app', 'mobile_app', 'api', 'external_network', 'internal_network', 'cloud',
        'wireless', 'thick_client', 'social_engineering', 'physical', 'red_team',
      ].sort(),
    )
  })

  it('lets a lead create a new engagement', async () => {
    const user = userEvent.setup()
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
      {
        method: 'POST',
        url: '/api/v1/engagements',
        status: 201,
        json: { ...fixtures.engagement, id: ids.engagementNew, client_name: 'NewClient' },
      },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })

    await user.type(await screen.findByLabelText('Client name'), 'NewClient')
    await user.click(screen.getByRole('button', { name: 'Create' }))

    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
      expect(post).toBeTruthy()
      expect(JSON.parse(post![1]!.body as string)).toEqual({
        client_name: 'NewClient',
        engagement_type: 'web_app',
      })
    })
  })

  it('persists the SELECTED (non-default) engagement type on creation', async () => {
    const user = userEvent.setup()
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
      {
        method: 'POST',
        url: '/api/v1/engagements',
        status: 201,
        json: { ...fixtures.engagement, id: ids.engagementNew, engagement_type: 'red_team' },
      },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })

    await user.type(await screen.findByLabelText('Client name'), 'RedClient')
    // Options display friendly labels; select the Red Team option.
    await user.selectOptions(screen.getByLabelText('Type'), 'red_team')
    expect(screen.getByRole('option', { name: 'Red Team' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Create' }))

    await waitFor(() => {
      const post = fetchMock.mock.calls.find(([, init]) => init?.method === 'POST')
      expect(post).toBeTruthy()
      // The chosen type — not the default web_app — is what gets sent/persisted.
      expect(JSON.parse(post![1]!.body as string)).toEqual({
        client_name: 'RedClient',
        engagement_type: 'red_team',
      })
    })
  })

  it('shows a lead the create-oriented empty state', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: lead },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })
    expect(await screen.findByText(/Create one above to get started/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create' })).toBeInTheDocument()
  })

  it('shows a consultant the assigned empty state with no create form', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: consultant },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
    ])
    renderWithProviders(<EngagementListPage />, { route: '/engagements' })
    expect(await screen.findByText('No engagements assigned yet.')).toBeInTheDocument()
    // No create affordance for consultants.
    expect(screen.queryByRole('button', { name: 'Create' })).toBeNull()
    expect(screen.queryByText('New engagement')).toBeNull()
  })
})
