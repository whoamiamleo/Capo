import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import { AuditLogPage } from './AuditLogPage'
import { RequireRoot } from '../components/RequireRoot'
import type { AuditEntry, UserRole } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

const entry = (over: Partial<AuditEntry> = {}): AuditEntry => ({
  id: crypto.randomUUID(),
  event_type: 'login_success',
  actor_user_id: '11111111-1111-4111-8111-111111111111',
  actor_email: 'alice@crew.internal',
  actor_name: 'Alice',
  target_user_id: null,
  target_email: null,
  target_name: null,
  outcome: 'success',
  source_ip: '10.0.0.9',
  detail: null,
  created_at: '2026-07-08T12:00:00Z',
  ...over,
})

describe('AuditLogPage', () => {
  it('renders audit records with actor snapshot and event type', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/audit',
        json: [
          entry({ event_type: 'login_success', actor_email: 'alice@crew.internal' }),
          entry({
            event_type: 'role_change',
            actor_email: 'root@crew.internal',
            target_email: 'bob@crew.internal',
            detail: { old_role: 'consultant', new_role: 'lead' },
          }),
        ],
      },
    ])
    renderWithProviders(<AuditLogPage />)

    // Sync on the table (only present once data loads) — 'login_success' also
    // appears as a filter <option>, so scope assertions to the table.
    const table = await screen.findByRole('table')
    expect(within(table).getByText('login_success')).toBeInTheDocument()
    expect(within(table).getByText('role_change')).toBeInTheDocument()
    expect(
      within(table).getByText((t) => t.includes('alice@crew.internal')),
    ).toBeInTheDocument()
    // Detail renders humanized (key underscores → spaces), not raw JSON.
    expect(within(table).getByText('old role')).toBeInTheDocument()
    expect(within(table).getByText('new role')).toBeInTheDocument()
    expect(within(table).getByText('lead')).toBeInTheDocument()
    // No raw JSON blob is shown.
    expect(within(table).queryByText(/\{"old_role"/)).toBeNull()
  })

  it('humanizes an arbitrary detail shape (generic key→label, not hardcoded)', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/audit',
        json: [
          entry({
            event_type: 'settings_changed',
            detail: { added_registration_domain: 'livecheck.example' },
          }),
        ],
      },
    ])
    renderWithProviders(<AuditLogPage />)
    const table = await screen.findByRole('table')
    expect(within(table).getByText('added registration domain')).toBeInTheDocument()
    expect(within(table).getByText('livecheck.example')).toBeInTheDocument()
  })

  it('renders the timestamp on a single line as readable UTC', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/audit',
        json: [entry({ created_at: '2026-07-09T16:54:32Z' })],
      },
    ])
    renderWithProviders(<AuditLogPage />)
    const table = await screen.findByRole('table')
    // One contiguous string (no per-part wrapping into separate nodes).
    const cell = within(table).getByText('2026-07-09 16:54:32')
    expect(cell).toBeInTheDocument()
    expect(cell).toHaveClass('audit-time')
  })

  it('filters by event type (issues a scoped query)', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/audit', json: [entry()] },
    ])
    const user = userEvent.setup()
    renderWithProviders(<AuditLogPage />)
    await screen.findByText('login_success')

    await user.selectOptions(screen.getByLabelText('Filter by event type'), 'role_change')
    await waitFor(() => {
      const scoped = fetchMock.mock.calls.find(([url]) =>
        String(url).includes('/audit?') && String(url).includes('event_type=role_change'),
      )
      expect(scoped).toBeTruthy()
    })
  })
})

describe('AuditLogPage — event type filter', () => {
  // Mirrors backend AuditEventType. Every recorded type must be filterable.
  const BACKEND_EVENT_TYPES = [
    'login_success', 'login_failure', 'logout',
    'role_change', 'user_created', 'user_deleted',
    'ownership_transferred', 'member_added', 'member_removed',
    'manager_granted', 'manager_revoked', 'engagement_deleted',
    'registration_allowed', 'registration_duplicate', 'registration_rejected',
    'email_verified', 'verification_resent', 'email_send_failed',
    'password_reset_requested', 'verification_link_issued', 'password_reset', 'password_changed',
    'settings_changed', 'create_root', 'catalogue_changed', 'rate_limit_triggered',
  ]

  it('offers every backend event type as a filter option', async () => {
    installFetchMock([{ method: 'GET', url: '/api/v1/audit', json: [] }])
    renderWithProviders(<AuditLogPage />)
    const select = await screen.findByLabelText('Filter by event type')
    const offered = within(select)
      .getAllByRole('option')
      .map((o) => (o as HTMLOptionElement).value)
      .filter(Boolean)
    expect(offered.sort()).toEqual([...BACKEND_EVENT_TYPES].sort())
  })
})

describe('RequireRoot — audit viewer is root-only', () => {
  const mountAt = (role: UserRole) => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: { ...fixtures.user, role } },
      { method: 'GET', url: '/api/v1/audit', json: [] },
    ])
    return renderWithProviders(
      <Routes>
        <Route element={<RequireRoot />}>
          <Route path="/audit" element={<AuditLogPage />} />
        </Route>
        <Route path="/engagements" element={<div>ENGAGEMENTS HOME</div>} />
      </Routes>,
      { route: '/audit' },
    )
  }

  it('renders for root', async () => {
    mountAt('root')
    expect(await screen.findByRole('heading', { name: /security audit log/i })).toBeInTheDocument()
  })

  it('redirects an admin away', async () => {
    mountAt('admin')
    expect(await screen.findByText('ENGAGEMENTS HOME')).toBeInTheDocument()
  })

  it('redirects a consultant away', async () => {
    mountAt('consultant')
    expect(await screen.findByText('ENGAGEMENTS HOME')).toBeInTheDocument()
  })
})

describe('AuditLogPage — the description is plain prose', () => {
  it('states what the log is without banned punctuation', async () => {
    installFetchMock([{ method: 'GET', url: '/api/v1/audit', json: [entry()] }])
    renderWithProviders(<AuditLogPage />)

    const desc = await screen.findByText(/Append-only record/)
    // No semicolons, sentence-colons, or em/en dashes. Scoped to the description:
    // the table itself renders an em dash as its "no value" placeholder, which is
    // a glyph rather than prose and is deliberately left alone.
    expect(desc.textContent).not.toMatch(/[;:—–]/)
  })
})
