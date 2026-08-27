import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { TransferOwnership } from './TransferOwnership'
import type { MemberDetail } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { renderWithProviders } from '../test/utils'

const EID = 'eng-1'
const OWNER = 'owner-uuid'
const DEPUTY = 'deputy-uuid'
const CONS = 'cons-uuid'

function member(over: Partial<MemberDetail> & { user_id: string; name: string }): MemberDetail {
  return {
    email: `${over.name.toLowerCase()}@x.test`,
    role: 'member',
    user_role: 'consultant',
    is_manager: false,
    ...over,
  }
}

const owner = member({ user_id: OWNER, name: 'Owner', role: 'lead', user_role: 'lead', is_manager: true })
const deputy = member({ user_id: DEPUTY, name: 'Deputy', role: 'lead', user_role: 'lead' })
const consultant = member({ user_id: CONS, name: 'Connie', role: 'member', user_role: 'consultant' })

describe('TransferOwnership', () => {
  it('offers only eligible members (never the owner or consultants)', async () => {
    renderWithProviders(
      <TransferOwnership engagementId={EID} members={[owner, deputy, consultant]} ownerId={OWNER} />,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /transfer ownership…/i }))

    const select = screen.getByLabelText('New owner') as HTMLSelectElement
    const options = Array.from(select.options).map((o) => o.textContent)
    // Deputy (a lead) is offered; the current owner and the consultant are not.
    expect(options.some((t) => t?.includes('Deputy'))).toBe(true)
    expect(options.some((t) => t?.includes('Owner'))).toBe(false)
    expect(options.some((t) => t?.includes('Connie'))).toBe(false)
  })

  it('prompts to add a member when nobody is eligible', () => {
    // Only the owner and a consultant — no eligible target.
    renderWithProviders(
      <TransferOwnership engagementId={EID} members={[owner, consultant]} ownerId={OWNER} />,
    )
    expect(screen.getByText(/add an admin or lead as a member first/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /transfer ownership…/i })).toBeNull()
  })

  it('gates the transfer behind a type-to-confirm and posts the new owner id', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: `/api/v1/engagements/${EID}/transfer`, json: { created_by: DEPUTY } },
    ])
    const user = userEvent.setup()
    renderWithProviders(
      <TransferOwnership engagementId={EID} members={[owner, deputy]} ownerId={OWNER} />,
    )

    await user.click(screen.getByRole('button', { name: /transfer ownership…/i }))
    await user.selectOptions(screen.getByLabelText('New owner'), DEPUTY)

    // The commit button stays disabled until the typed name matches exactly.
    const commit = screen.getByRole('button', { name: 'Transfer ownership' })
    expect(commit).toBeDisabled()

    await user.type(screen.getByLabelText(/type/i), 'Deputy')
    expect(commit).toBeEnabled()

    await user.click(commit)
    await waitFor(() => {
      const post = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith(`/engagements/${EID}/transfer`),
      )
      expect(post).toBeTruthy()
      expect(JSON.parse(post![1]!.body as string)).toEqual({ new_owner_id: DEPUTY })
    })
  })

  it('warns that the current owner becomes a plain member', async () => {
    renderWithProviders(
      <TransferOwnership engagementId={EID} members={[owner, deputy]} ownerId={OWNER} />,
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /transfer ownership…/i }))
    expect(screen.getByText(/you will become a plain member/i)).toBeInTheDocument()
  })
})
