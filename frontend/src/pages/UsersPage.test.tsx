import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '../App'
import { UsersPage } from './UsersPage'
import type { UserAdminView } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

const meAs = (id: string, role: string) => ({ ...fixtures.user, id, role })

function rows(...users: UserAdminView[]) {
  return { method: 'GET' as const, url: '/api/v1/users', json: users }
}
const u = (id: string, name: string, role: UserAdminView['role']): UserAdminView => ({
  id,
  name,
  email: `${name.toLowerCase()}@x.test`,
  role,
})

describe('UsersPage', () => {
  it('admin viewer: no admin target, root + own rows locked, id never shown', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('admin-self', 'admin') },
      rows(
        u('root-1', 'Rooty', 'root'),
        u('admin-self', 'Addy', 'admin'),
        u('lead-secret-1234', 'Leady', 'lead'),
        u('cons-1', 'Connie', 'consultant'),
      ),
    ])
    renderWithProviders(<UsersPage />)

    await screen.findByText('Leady')
    // Admin cannot grant admin → no admin option anywhere.
    expect(screen.queryByRole('option', { name: 'admin' })).toBeNull()
    // Root row is locked (a badge, not a select).
    expect(screen.getByLabelText('Role for Rooty').tagName).toBe('SPAN')
    // The viewer's own row is locked, with a "you" indicator.
    expect(screen.getByLabelText('Role for Addy').tagName).toBe('SPAN')
    expect(screen.getByText('you')).toBeInTheDocument()
    // A normal row is editable.
    expect(screen.getByLabelText('Role for Leady').tagName).toBe('SELECT')
    // The id is data-only — never rendered.
    expect(screen.queryByText('lead-secret-1234')).toBeNull()
  })

  it('root viewer: can set admin, own row locked, admin-promotion confirms and PATCHes', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('root-self', 'root') },
      rows(
        u('root-self', 'Rooty', 'root'),
        u('cons-secret-9', 'Connie', 'consultant'),
      ),
      { method: 'PATCH', url: '/api/v1/users/cons-secret-9/role', json: {} },
    ])
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderWithProviders(<UsersPage />)

    const connie = (await screen.findByLabelText('Role for Connie')) as HTMLSelectElement
    // Root sees the admin target.
    expect(within(connie).getByRole('option', { name: 'admin' })).toBeInTheDocument()
    // Own (root) row is locked.
    expect(screen.getByLabelText('Role for Rooty').tagName).toBe('SPAN')

    await user.selectOptions(connie, 'admin')
    expect(confirmSpy).toHaveBeenCalled() // promotion-to-admin confirms
    await waitFor(() => {
      const patch = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'PATCH' && String(url).endsWith('/users/cons-secret-9/role'),
      )
      expect(patch).toBeTruthy()
      expect(JSON.parse(patch![1]!.body as string)).toEqual({ role: 'admin' })
    })
    expect(screen.queryByText('cons-secret-9')).toBeNull()
  })

  it('plain change (consultant→lead) needs no confirmation', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('root-self', 'root') },
      rows(u('root-self', 'Rooty', 'root'), u('cons-2', 'Connie', 'consultant')),
      { method: 'PATCH', url: '/api/v1/users/cons-2/role', json: {} },
    ])
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderWithProviders(<UsersPage />)

    const connie = (await screen.findByLabelText('Role for Connie')) as HTMLSelectElement
    await user.selectOptions(connie, 'lead')
    expect(confirmSpy).not.toHaveBeenCalled()
    await waitFor(() => {
      const patch = fetchMock.mock.calls.find(
        ([url, init]) => init?.method === 'PATCH' && String(url).endsWith('/users/cons-2/role'),
      )
      expect(JSON.parse(patch![1]!.body as string)).toEqual({ role: 'lead' })
    })
  })

  it('admin viewer: delete shown for lead/consultant, hidden for admin/root/self', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('admin-self', 'admin') },
      rows(
        u('root-1', 'Rooty', 'root'),
        u('admin-self', 'Addy', 'admin'),
        u('admin-2', 'Otto', 'admin'),
        u('lead-1', 'Leady', 'lead'),
        u('cons-1', 'Connie', 'consultant'),
      ),
    ])
    renderWithProviders(<UsersPage />)
    await screen.findByText('Leady')

    expect(screen.getByRole('button', { name: 'Delete Leady' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete Connie' })).toBeInTheDocument()
    // Not on another admin, not on root, not on self.
    expect(screen.queryByRole('button', { name: 'Delete Otto' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Delete Rooty' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Delete Addy' })).toBeNull()
  })

  it('root viewer: delete shown for admin/lead/consultant, hidden for root/self', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('root-self', 'root') },
      rows(
        u('root-self', 'Rooty', 'root'),
        u('admin-1', 'Addy', 'admin'),
        u('cons-1', 'Connie', 'consultant'),
      ),
    ])
    renderWithProviders(<UsersPage />)
    await screen.findByText('Addy')

    expect(screen.getByRole('button', { name: 'Delete Addy' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Delete Connie' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete Rooty' })).toBeNull()
  })

  it('deletes after a confirm and calls DELETE', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('admin-self', 'admin') },
      rows(u('admin-self', 'Addy', 'admin'), u('cons-9', 'Connie', 'consultant')),
      { method: 'DELETE', url: '/api/v1/users/cons-9', status: 204 },
    ])
    const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderWithProviders(<UsersPage />)

    await user.click(await screen.findByRole('button', { name: 'Delete Connie' }))
    expect(confirmSpy).toHaveBeenCalled() // destructive → confirm required
    await waitFor(() => {
      const del = fetchMock.mock.calls.find(
        ([url, init]) => init?.method === 'DELETE' && String(url).endsWith('/users/cons-9'),
      )
      expect(del).toBeTruthy()
    })
  })

  it('surfaces the owns-engagements block (409) message', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('admin-self', 'admin') },
      rows(u('admin-self', 'Addy', 'admin'), u('lead-9', 'Leady', 'lead')),
      {
        method: 'DELETE',
        url: '/api/v1/users/lead-9',
        status: 409,
        json: { detail: 'This user owns 3 engagement(s). Transfer ownership or delete those engagements first.' },
      },
    ])
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    const user = userEvent.setup()
    renderWithProviders(<UsersPage />)

    await user.click(await screen.findByRole('button', { name: 'Delete Leady' }))
    expect(await screen.findByText(/owns 3 engagement/i)).toBeInTheDocument()
  })

  it('route + nav are gated: a consultant is redirected away from /users', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: meAs('c1', 'consultant') },
      { method: 'GET', url: '/api/v1/instance', json: { company: null } },
      { method: 'GET', url: '/api/v1/engagements', json: [] },
    ])
    renderWithProviders(<AppRoutes />, { route: '/users' })

    // Redirected to engagements; the Users screen and its nav link are absent.
    expect(await screen.findByRole('heading', { name: 'Engagements' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Users')).toBeNull()
    expect(screen.queryByRole('link', { name: 'Users' })).toBeNull()
  })
})
