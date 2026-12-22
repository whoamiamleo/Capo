import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { MembersPanel } from './MembersPanel'
import type { MemberDetail } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { renderWithProviders } from '../test/utils'

const EID = 'eng-1'
const OWNER = 'owner-uuid'
const DEPUTY = 'deputy-uuid'
const ME = 'me-uuid'

function member(over: Partial<MemberDetail> & { user_id: string; name: string }): MemberDetail {
  return {
    email: `${over.name.toLowerCase()}@x.test`,
    role: 'member',
    user_role: 'consultant',
    is_manager: false,
    ...over,
  }
}

const owner = member({
  user_id: OWNER,
  name: 'Owner',
  role: 'lead',
  user_role: 'lead',
  is_manager: true,
})

describe('MembersPanel', () => {
  it('is read-only for a non-manager member (no controls, no add)', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/members`,
        json: [owner, member({ user_id: ME, name: 'Me' })],
      },
    ])
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId={ME} currentUserRole="consultant" />,
    )

    expect(await screen.findByText('Owner')).toBeInTheDocument()
    expect(screen.queryByLabelText('Add a member')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Remove' })).toBeNull()
    expect(screen.queryByRole('button', { name: /manager/i })).toBeNull()
  })

  it('shows manager controls but never on the owner', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/members`,
        json: [
          owner,
          member({ user_id: DEPUTY, name: 'Deputy', role: 'lead', user_role: 'lead' }),
        ],
      },
    ])
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId="admin-id" currentUserRole="admin" />,
    )

    expect(await screen.findByLabelText('Add a member')).toBeInTheDocument()
    // Wait for the roster to load, then assert the controls.
    expect(await screen.findByText('Deputy')).toBeInTheDocument()
    // Deputy (a lead, non-owner) can be removed and made a manager...
    expect(screen.getByRole('button', { name: 'Make manager' })).toBeInTheDocument()
    // ...but only the one non-owner row exposes Remove (the owner has none).
    expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(1)
  })

  it('search shows name + email (never the id) and adds by id', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: `/api/v1/engagements/${EID}/members`, json: [owner] },
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/member-search`,
        json: [{ id: 'bob-guid-9999', name: 'Bob', email: 'bob@x.test' }],
      },
      { method: 'POST', url: `/api/v1/engagements/${EID}/members`, status: 201, json: {} },
    ])
    const user = userEvent.setup()
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId="admin-id" currentUserRole="admin" />,
    )

    await user.type(await screen.findByLabelText('Add a member'), 'bob')

    expect(await screen.findByText('Bob')).toBeInTheDocument()
    expect(screen.getByText('bob@x.test')).toBeInTheDocument()
    // The GUID is data only — never rendered.
    expect(screen.queryByText('bob-guid-9999')).toBeNull()

    await user.click(screen.getByRole('button', { name: /Bob/ }))
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith(`/engagements/${EID}/members`),
      )
      expect(post).toBeTruthy()
      expect(JSON.parse(post![1]!.body as string)).toEqual({ user_id: 'bob-guid-9999' })
    })
  })

  it('does not search until three characters are typed, and says so', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: `/api/v1/engagements/${EID}/members`, json: [owner] },
      { method: 'GET', url: `/api/v1/engagements/${EID}/member-search`, json: [] },
    ])
    const user = userEvent.setup()
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId="admin-id" currentUserRole="admin" />,
    )
    await user.type(await screen.findByLabelText('Add a member'), 'bo')
    expect(screen.getByText('Type at least 3 characters to search.')).toBeInTheDocument()
    await new Promise((r) => setTimeout(r, 400))
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('member-search'))).toBe(false)

    await user.type(screen.getByLabelText('Add a member'), 'b')
    await waitFor(() =>
      expect(fetchMock.mock.calls.some(([url]) => String(url).includes('member-search?q=bob'))).toBe(true),
    )
    expect(screen.queryByText('Type at least 3 characters to search.')).toBeNull()
  })

  it('shows "owner" (not the redundant "manager") on the owner; "manager" only on a non-owner manager', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/members`,
        json: [
          owner, // owner + is_manager: true (global role lead)
          member({ user_id: DEPUTY, name: 'Deputy', role: 'lead', user_role: 'lead', is_manager: true }),
          member({ user_id: 'plain-uuid', name: 'Plain', user_role: 'consultant' }),
        ],
      },
    ])
    // Viewer is a non-member consultant → read-only roster, badges only.
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId={ME} currentUserRole="consultant" />,
    )

    const rowOf = (name: string) =>
      screen.getByText(name).closest('.member-row') as HTMLElement
    const ownerRow = within((await screen.findByText('Owner')).closest('.member-row') as HTMLElement)
    const deputyRow = within(rowOf('Deputy'))
    const plainRow = within(rowOf('Plain'))

    // Owner: "owner" badge shown, redundant "manager" hidden, global-role badge intact.
    expect(ownerRow.getByText('owner')).toBeInTheDocument()
    expect(ownerRow.queryByText('manager')).toBeNull()
    expect(ownerRow.getByText('lead')).toBeInTheDocument()

    // Non-owner manager: "manager" is meaningful → shown; not the owner.
    expect(deputyRow.getByText('manager')).toBeInTheDocument()
    expect(deputyRow.queryByText('owner')).toBeNull()
    expect(deputyRow.getByText('lead')).toBeInTheDocument()

    // Plain member: neither badge; global-role badge still renders.
    expect(plainRow.queryByText('manager')).toBeNull()
    expect(plainRow.queryByText('owner')).toBeNull()
    expect(plainRow.getByText('consultant')).toBeInTheDocument()
  })

  it('a non-owner manager cannot unseat another manager, but can remove a plain member', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/members`,
        json: [
          owner,
          member({ user_id: ME, name: 'Me', role: 'lead', user_role: 'lead', is_manager: true }),
          member({ user_id: DEPUTY, name: 'Deputy', role: 'lead', user_role: 'lead', is_manager: true }),
          member({ user_id: 'plain-uuid', name: 'Plain', user_role: 'consultant' }),
        ],
      },
    ])
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId={ME} currentUserRole="lead" />,
    )

    const deputyRow = within((await screen.findByText('Deputy')).closest('.member-row') as HTMLElement)
    const plainRow = within(screen.getByText('Plain').closest('.member-row') as HTMLElement)
    expect(deputyRow.queryByRole('button', { name: 'Revoke manager' })).toBeNull()
    expect(deputyRow.queryByRole('button', { name: 'Remove' })).toBeNull()
    expect(plainRow.getByRole('button', { name: 'Remove' })).toBeInTheDocument()
  })

  it('the owner can revoke and remove another manager', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: `/api/v1/engagements/${EID}/members`,
        json: [
          owner,
          member({ user_id: DEPUTY, name: 'Deputy', role: 'lead', user_role: 'lead', is_manager: true }),
        ],
      },
    ])
    renderWithProviders(
      <MembersPanel engagementId={EID} ownerId={OWNER} currentUserId={OWNER} currentUserRole="lead" />,
    )

    const deputyRow = within((await screen.findByText('Deputy')).closest('.member-row') as HTMLElement)
    expect(deputyRow.getByRole('button', { name: 'Revoke manager' })).toBeInTheDocument()
    expect(deputyRow.getByRole('button', { name: 'Remove' })).toBeInTheDocument()
  })
})
