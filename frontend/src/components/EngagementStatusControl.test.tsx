import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import {
  EngagementStatusBadge,
  EngagementStatusControl,
} from './EngagementStatusControl'
import type { EngagementStatus, MemberDetail } from '../api/types'
import { ENGAGEMENT_STATUS_BADGE, ENGAGEMENT_STATUS_LABELS } from '../lib/status'
import { installFetchMock, type MockRoute } from '../test/mockFetch'
import { renderWithProviders } from '../test/utils'

const EID = 'eng-1'
const OWNER = 'owner-uuid'
const MANAGER = 'manager-uuid'
const MEMBER = 'member-uuid'

function member(over: Partial<MemberDetail> & { user_id: string }): MemberDetail {
  return {
    name: 'X',
    email: 'x@x.test',
    role: 'member',
    user_role: 'consultant',
    is_manager: false,
    ...over,
  }
}

const roster: MemberDetail[] = [
  member({ user_id: OWNER, name: 'Owner', role: 'lead', user_role: 'lead', is_manager: true }),
  member({ user_id: MANAGER, name: 'Manager', is_manager: true }),
  member({ user_id: MEMBER, name: 'Member' }),
]

function mock(routes: MockRoute[] = []) {
  return installFetchMock([
    { method: 'GET', url: `/api/v1/engagements/${EID}/members`, json: roster },
    ...routes,
  ])
}

const control = (
  currentUserId: string,
  currentUserRole: 'consultant' | 'lead' | 'admin' | 'root' | undefined,
  status: EngagementStatus = 'planning',
) => (
  <EngagementStatusControl
    engagementId={EID}
    status={status}
    ownerId={OWNER}
    currentUserId={currentUserId}
    currentUserRole={currentUserRole}
  />
)

describe('EngagementStatusControl — manager gating', () => {
  it('lets an engagement-manager change status via the existing PATCH, then re-renders', async () => {
    const fetchMock = mock([
      {
        method: 'PATCH',
        url: `/api/v1/engagements/${EID}`,
        json: { id: EID, status: 'active' },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(control(MANAGER, 'consultant'))

    const select = await screen.findByLabelText('Engagement status')
    expect(select).toHaveValue('planning')
    await user.selectOptions(select, 'active')

    await waitFor(() => {
      const patch = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'PATCH' && String(url).endsWith(`/engagements/${EID}`),
      )
      expect(patch).toBeTruthy()
      // The exact body the manager-gated endpoint expects.
      expect(JSON.parse(patch![1]!.body as string)).toEqual({ status: 'active' })
    })
  })

  it('owner and instance admin/root also get the control', async () => {
    mock()
    const { rerender } = renderWithProviders(control(OWNER, 'lead'))
    expect(await screen.findByLabelText('Engagement status')).toBeInTheDocument()

    rerender(control('some-admin', 'admin'))
    expect(await screen.findByLabelText('Engagement status')).toBeInTheDocument()

    rerender(control('some-root', 'root'))
    expect(await screen.findByLabelText('Engagement status')).toBeInTheDocument()
  })

  it('a plain consultant member sees the status READ-ONLY — no control at all', async () => {
    mock()
    renderWithProviders(control(MEMBER, 'consultant', 'active'))

    // The badge is shown...
    expect(await screen.findByText('Active')).toBeInTheDocument()
    // ...but there is no way to change it.
    expect(screen.queryByLabelText('Engagement status')).toBeNull()
    expect(screen.queryByRole('combobox')).toBeNull()
  })

  it('offers all five lifecycle states in the dropdown', async () => {
    mock()
    renderWithProviders(control(MANAGER, 'consultant'))
    await screen.findByLabelText('Engagement status')
    const options = screen.getAllByRole('option').map((o) => o.textContent)
    expect(options).toEqual(['Planning', 'Active', 'On hold', 'Completed', 'Cancelled'])
  })
})

describe('EngagementStatusBadge — all five states are visually distinct', () => {
  it('renders each state with its own label and badge class', () => {
    const states: EngagementStatus[] = [
      'planning',
      'active',
      'on_hold',
      'completed',
      'cancelled',
    ]
    const classes = states.map((s) => {
      const { container, unmount } = render(<EngagementStatusBadge status={s} />)
      const badge = container.querySelector('.badge') as HTMLElement
      expect(badge).toHaveTextContent(ENGAGEMENT_STATUS_LABELS[s])
      expect(badge).toHaveClass(ENGAGEMENT_STATUS_BADGE[s])
      const cls = ENGAGEMENT_STATUS_BADGE[s]
      unmount()
      return cls
    })
    // No two states collapse to the same style (the bug this fixes).
    expect(new Set(classes).size).toBe(states.length)
  })
})
