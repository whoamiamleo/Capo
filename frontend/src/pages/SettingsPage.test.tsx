import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'
import { SettingsPage } from './SettingsPage'
import { RequireRoot } from '../components/RequireRoot'
import type { UserRole } from '../api/types'
import { installFetchMock } from '../test/mockFetch'
import { fixtures, renderWithProviders } from '../test/utils'

describe('SettingsPage — notes-policy toggle', () => {
  it('reflects the current setting and writes the inverse on toggle', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
      {
        method: 'PUT',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: false, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    const toggle = await screen.findByRole('switch')
    expect(toggle).toBeChecked()

    await user.click(toggle)

    await waitFor(() => {
      const put = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'PUT' && String(url).endsWith('/settings'),
      )
      expect(put).toBeTruthy()
      // PUT is a full replacement: both fields sent, toggle flipped, domains preserved.
      expect(JSON.parse((put![1] as RequestInit).body as string)).toEqual({
        notes_policy_enabled: false,
        allowed_registration_domains: ['crew.internal'],
      })
    })
  })

  it('shows the disabled copy when enforcement is off', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: false, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    renderWithProviders(<SettingsPage />)

    expect(await screen.findByRole('switch')).not.toBeChecked()
    expect(screen.getByText(/notes are freely writable/i)).toBeInTheDocument()
  })

  it('lists domains as entries and adds one via the structured endpoint', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
      {
        method: 'POST',
        url: '/api/v1/settings/registration-domains',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal', 'example.org'],
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    // Existing domain shown as a discrete entry with its own remove control.
    expect(await screen.findByText('crew.internal')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove crew.internal' })).toBeInTheDocument()

    const input = screen.getByLabelText('Add a registration domain')
    expect(input).toHaveAttribute('placeholder', 'example.com')  // neutral placeholder
    await user.type(input, 'example.org')
    await user.click(screen.getByRole('button', { name: /add domain/i }))

    await waitFor(() => {
      const post = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith('/settings/registration-domains'),
      )
      expect(post).toBeTruthy()
      expect(JSON.parse((post![1] as RequestInit).body as string)).toEqual({ domain: 'example.org' })
    })
  })

  it('rejects a malformed domain client-side without calling the API', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByText('crew.internal')

    await user.type(screen.getByLabelText('Add a registration domain'), 'not a domain')
    await user.click(screen.getByRole('button', { name: /add domain/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/bare domain/i)
    const posted = fetchMock.mock.calls.some(([url]) =>
      String(url).endsWith('/settings/registration-domains'),
    )
    expect(posted).toBe(false)
  })

  it('rejects a duplicate domain without calling the API', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByText('crew.internal')

    await user.type(screen.getByLabelText('Add a registration domain'), 'CREW.INTERNAL')
    await user.click(screen.getByRole('button', { name: /add domain/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/already in the list/i)
  })

  it('allows removing the last remaining domain (empty = registration closed)', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    renderWithProviders(<SettingsPage />)
    await screen.findByText('crew.internal')
    // The domain allowlist may be emptied — the sole domain's remove control is
    // NOT disabled (emptying both lists just closes registration).
    expect(screen.getByRole('button', { name: 'Remove crew.internal' })).toBeEnabled()
  })

  it('removes a domain via the structured endpoint', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal', 'example.org'],
        },
      },
      {
        method: 'DELETE',
        url: '/api/v1/settings/registration-domains/example.org',
        json: { notes_policy_enabled: true, allowed_registration_domains: ['crew.internal'] },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByText('example.org')

    await user.click(screen.getByRole('button', { name: 'Remove example.org' }))
    await waitFor(() => {
      const del = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'DELETE' &&
          String(url).endsWith('/settings/registration-domains/example.org'),
      )
      expect(del).toBeTruthy()
    })
  })

  // --- Explicit-email allowlist chip UI ------------------------------------
  it('lists allowed emails as entries and adds one via the structured endpoint', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: ['contractor@example.com'],
        },
      },
      {
        method: 'POST',
        url: '/api/v1/settings/registration-emails',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: ['contractor@example.com', 'temp@example.net'],
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    // Existing email shown as a discrete entry with its own remove control.
    expect(await screen.findByText('contractor@example.com')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Remove contractor@example.com' })).toBeInTheDocument()

    const input = screen.getByLabelText('Add a registration email')
    expect(input).toHaveAttribute('placeholder', 'contractor@example.com')
    await user.type(input, 'temp@example.net')
    await user.click(screen.getByRole('button', { name: /add email/i }))

    await waitFor(() => {
      const post = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'POST' && String(url).endsWith('/settings/registration-emails'),
      )
      expect(post).toBeTruthy()
      expect(JSON.parse((post![1] as RequestInit).body as string)).toEqual({
        email: 'temp@example.net',
      })
    })
  })

  it('rejects a malformed email client-side without calling the API', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: [],
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByLabelText('Add a registration email')

    await user.type(screen.getByLabelText('Add a registration email'), 'not-an-email')
    await user.click(screen.getByRole('button', { name: /add email/i }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/full email address/i)
    const posted = fetchMock.mock.calls.some(([url]) =>
      String(url).endsWith('/settings/registration-emails'),
    )
    expect(posted).toBe(false)
  })

  it('rejects a duplicate email (case-insensitive) without calling the API', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: ['contractor@example.com'],
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByText('contractor@example.com')

    await user.type(screen.getByLabelText('Add a registration email'), 'Contractor@Example.com')
    await user.click(screen.getByRole('button', { name: /add email/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/already in the list/i)
  })

  it('removes an email via the structured endpoint (no last-entry lock)', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: ['contractor@example.com'],
        },
      },
      {
        method: 'DELETE',
        url: /\/settings\/registration-emails\//,
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: [],
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)
    await screen.findByText('contractor@example.com')

    // The sole email's remove control is NOT disabled — the email list may empty.
    const removeBtn = screen.getByRole('button', { name: 'Remove contractor@example.com' })
    expect(removeBtn).toBeEnabled()
    await user.click(removeBtn)

    await waitFor(() => {
      const del = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'DELETE' &&
          String(url).includes('/settings/registration-emails/'),
      )
      expect(del).toBeTruthy()
      expect(String(del![0])).toContain(encodeURIComponent('contractor@example.com'))
    })
  })
})

describe('RequireRoot — settings screen is root-only', () => {
  const mountAt = (role: UserRole) => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: { ...fixtures.user, role } },
    ])
    return renderWithProviders(
      <Routes>
        <Route element={<RequireRoot />}>
          <Route path="/settings" element={<div>SETTINGS SCREEN</div>} />
        </Route>
        <Route path="/engagements" element={<div>ENGAGEMENTS HOME</div>} />
      </Routes>,
      { route: '/settings' },
    )
  }

  it('renders the screen for root', async () => {
    mountAt('root')
    expect(await screen.findByText('SETTINGS SCREEN')).toBeInTheDocument()
  })

  it('redirects an admin away (settings is above admin)', async () => {
    mountAt('admin')
    expect(await screen.findByText('ENGAGEMENTS HOME')).toBeInTheDocument()
    expect(screen.queryByText('SETTINGS SCREEN')).toBeNull()
  })

  it('redirects a consultant away', async () => {
    mountAt('consultant')
    expect(await screen.findByText('ENGAGEMENTS HOME')).toBeInTheDocument()
    expect(screen.queryByText('SETTINGS SCREEN')).toBeNull()
  })
})

describe('SettingsPage — company name', () => {
  it('prefills the current company and saves a rename via PUT /settings/company', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: [],
          company: 'Old Co',
        },
      },
      {
        method: 'PUT',
        url: '/api/v1/settings/company',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: [],
          company: 'New Co',
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    const input = (await screen.findByLabelText('Company name')) as HTMLInputElement
    expect(input.value).toBe('Old Co')

    await user.clear(input)
    await user.type(input, 'New Co')
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => {
      const put = fetchMock.mock.calls.find(
        ([url, init]) =>
          init?.method === 'PUT' && String(url).endsWith('/settings/company'),
      )
      expect(put).toBeTruthy()
      expect(JSON.parse((put![1] as RequestInit).body as string)).toEqual({
        company: 'New Co',
      })
    })
  })

  it('disables Save for an empty or unchanged company (no request possible)', async () => {
    const fetchMock = installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: [],
          company: 'Only Co',
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    const input = (await screen.findByLabelText('Company name')) as HTMLInputElement
    const save = screen.getByRole('button', { name: 'Save' })
    // Unchanged value → nothing to save.
    expect(input.value).toBe('Only Co')
    expect(save).toBeDisabled()
    // Cleared to empty → still disabled, so an empty name can never be submitted.
    await user.clear(input)
    expect(save).toBeDisabled()
    expect(
      fetchMock.mock.calls.some(
        ([url, init]) =>
          init?.method === 'PUT' && String(url).endsWith('/settings/company'),
      ),
    ).toBe(false)
  })
})

describe('SettingsPage — methodology import (root only)', () => {
  const SETTINGS = {
    notes_policy_enabled: true,
    allowed_registration_domains: ['crew.internal'],
    allowed_registration_emails: [],
    company: 'Acme',
  }
  const jsonRes = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })

  it('imports a valid methodology and shows the created result', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/settings', json: SETTINGS },
      {
        method: 'POST',
        url: '/api/v1/methodologies/import',
        json: {
          status: 'created',
          name: 'Acme Web',
          version: '1.0',
          cases: 3,
          inserted: 3,
          updated: 0,
          chains: 1,
          retained: 0,
          in_use_engagements: 0,
        },
      },
    ])
    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    const input = await screen.findByLabelText('Methodology JSON file')
    const file = new File([JSON.stringify({ name: 'Acme Web' })], 'm.json', {
      type: 'application/json',
    })
    await user.upload(input as HTMLInputElement, file)
    await user.click(screen.getByRole('button', { name: 'Import' }))

    const status = await screen.findByRole('status')
    expect(status).toHaveTextContent(/Created/)
    expect(status).toHaveTextContent(/Acme Web v1\.0/)
    expect(status).toHaveTextContent(/3 test case/)
    // The multipart upload actually hit the import endpoint.
    expect(
      fetchMock.mock.calls.some(
        ([url, init]) =>
          init?.method === 'POST' &&
          String(url).endsWith('/methodologies/import') &&
          init?.body instanceof FormData,
      ),
    ).toBe(true)
  })

  it('surfaces the in-use conflict and only clobbers after confirm', async () => {
    let importCalls = 0
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://localhost').pathname
      const method = (init?.method ?? 'GET').toUpperCase()
      if (method === 'GET' && path === '/api/v1/settings') return jsonRes(200, SETTINGS)
      if (method === 'POST' && path === '/api/v1/methodologies/import') {
        importCalls += 1
        if (importCalls === 1) {
          return jsonRes(409, {
            detail: {
              requires_confirmation: true,
              name: 'WSTG',
              version: '4.2',
              in_use_engagements: 2,
              message: "'WSTG' v4.2 is already used by 2 engagement(s).",
            },
          })
        }
        return jsonRes(200, {
          status: 'updated',
          name: 'WSTG',
          version: '4.2',
          cases: 97,
          inserted: 0,
          updated: 97,
          chains: 54,
          retained: 0,
          in_use_engagements: 2,
        })
      }
      return jsonRes(501, { detail: 'unmocked' })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    const input = await screen.findByLabelText('Methodology JSON file')
    await user.upload(
      input as HTMLInputElement,
      new File([JSON.stringify({ name: 'WSTG' })], 'w.json', { type: 'application/json' }),
    )
    await user.click(screen.getByRole('button', { name: 'Import' }))

    // First submit → conflict warning, no result yet.
    const warning = await screen.findByRole('alert')
    expect(warning).toHaveTextContent(/used by 2 engagement/i)
    expect(screen.queryByRole('status')).toBeNull()

    // Confirm → the second call clobbers; result appears.
    await user.click(screen.getByRole('button', { name: 'Confirm import' }))
    const status = await screen.findByRole('status')
    expect(status).toHaveTextContent(/Updated/)
    expect(status).toHaveTextContent(/used by 2 engagement/i)
    expect(importCalls).toBe(2)
  })
})

describe('SettingsPage — manage methodologies (root only)', () => {
  const SETTINGS = {
    notes_policy_enabled: true,
    allowed_registration_domains: ['crew.internal'],
    allowed_registration_emails: [],
    company: 'Acme',
  }
  const jsonRes = (status: number, body: unknown) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })

  it('lists methodologies with counts and disables delete for in-use ones', async () => {
    installFetchMock([
      { method: 'GET', url: '/api/v1/settings', json: SETTINGS },
      {
        method: 'GET',
        url: '/api/v1/methodologies/usage',
        json: [
          { id: 'm1', name: 'Sample', version: '1.0', test_case_count: 5, engagements_using: 0 },
          { id: 'm2', name: 'WSTG', version: '4.2', test_case_count: 97, engagements_using: 3 },
        ],
      },
    ])
    renderWithProviders(<SettingsPage />)

    expect(await screen.findByText('Sample')).toBeInTheDocument()
    expect(screen.getByText(/5 test case\(s\)/)).toBeInTheDocument()
    expect(screen.getByText(/in use by 3 engagement\(s\)/)).toBeInTheDocument()

    // Unused → deletable; in-use → disabled.
    expect(screen.getByRole('button', { name: 'Delete Sample v1.0' })).toBeEnabled()
    expect(screen.getByRole('button', { name: 'Delete' })).toBeDisabled() // WSTG (in use)
  })

  it('deletes an unused methodology after confirm and the row disappears', async () => {
    let usage = [
      { id: 'm1', name: 'Sample', version: '1.0', test_case_count: 5, engagements_using: 0 },
    ]
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = new URL(String(input), 'http://localhost').pathname
      const method = (init?.method ?? 'GET').toUpperCase()
      if (method === 'GET' && path === '/api/v1/settings') return jsonRes(200, SETTINGS)
      if (method === 'GET' && path === '/api/v1/methodologies/usage') return jsonRes(200, usage)
      if (method === 'DELETE' && path === '/api/v1/methodologies/m1') {
        usage = []
        return new Response(null, { status: 204 })
      }
      return jsonRes(501, { detail: 'unmocked' })
    })
    vi.stubGlobal('fetch', fetchMock)

    const user = userEvent.setup()
    renderWithProviders(<SettingsPage />)

    await screen.findByText('Sample')
    await user.click(screen.getByRole('button', { name: 'Delete Sample v1.0' }))
    // Two-step confirm.
    await user.click(screen.getByRole('button', { name: 'Confirm delete Sample v1.0' }))

    await waitFor(() => expect(screen.queryByText('Sample')).toBeNull())
    expect(
      fetchMock.mock.calls.some(
        ([url, init]) =>
          init?.method === 'DELETE' && String(url).endsWith('/methodologies/m1'),
      ),
    ).toBe(true)
    expect(await screen.findByText(/No methodologies in the catalogue/)).toBeInTheDocument()
  })
})

describe('SettingsPage — descriptions are plain prose', () => {
  // The same no-AI-tell punctuation standard as the chain rationales and the
  // notes policy: no semicolons, no colons as sentence punctuation, no em/en
  // dashes. Asserted on RENDERED text, which is what a reader actually sees.
  const BANNED = /[;:—–]/

  it('states every settings description without banned punctuation', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: ['crew.internal'],
          allowed_registration_emails: ['contractor@example.test'],
          company: 'Acme',
        },
      },
      {
        method: 'GET',
        url: '/api/v1/methodologies/usage',
        json: [
          { id: 'm1', name: 'M One', version: '1.0', test_case_count: 3, engagements_using: 2 },
        ],
      },
    ])
    renderWithProviders(<SettingsPage />)

    // Every user-facing description block on the page, named by a stable phrase.
    const descriptions = [
      /The instance-wide company name/,
      /notes must never contain sensitive data/,
      /Toggling never deletes acknowledgment records/,
      /An email may register if its/,
      /Allowed email domains/,
      /Allowed individual addresses/,
      /Upload a methodology definition/,
      /Every methodology in the catalogue/,
    ]
    for (const re of descriptions) {
      const el = await screen.findByText(re)
      expect(el.textContent, `banned punctuation in: ${el.textContent}`).not.toMatch(BANNED)
    }
  })

  it('describes the disabled policy state without banned punctuation too', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: { notes_policy_enabled: false, allowed_registration_domains: [] },
      },
    ])
    renderWithProviders(<SettingsPage />)
    const el = await screen.findByText(/Notes are freely writable/)
    expect(el.textContent).not.toMatch(BANNED)
  })
})

describe('SettingsPage — registration allowlist chips', () => {
  it('shows no empty-state prose: the input and add button already say what to do', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/settings',
        json: {
          notes_policy_enabled: true,
          allowed_registration_domains: [],
          allowed_registration_emails: [],
        },
      },
    ])
    renderWithProviders(<SettingsPage />)

    await screen.findByLabelText('Add a registration domain')
    expect(screen.queryByText(/No domains allowed/)).toBeNull()
    expect(screen.queryByText(/No individual addresses allowed/)).toBeNull()
    // Both lists still render, just empty.
    expect(screen.getByLabelText('Allowed domains')).toBeEmptyDOMElement()
    expect(screen.getByLabelText('Allowed emails')).toBeEmptyDOMElement()
  })
})

describe('SettingsPage — the notes-policy description says what the policy is about', () => {
  it('names sensitive data in both the enforced and disabled states', async () => {
    const render_ = (enabled: boolean) => {
      installFetchMock([
        {
          method: 'GET',
          url: '/api/v1/settings',
          json: { notes_policy_enabled: enabled, allowed_registration_domains: [] },
        },
      ])
      return renderWithProviders(<SettingsPage />)
    }

    render_(true)
    expect(await screen.findByText(/notes must never contain sensitive data/)).toBeInTheDocument()
    cleanup()

    render_(false)
    expect(await screen.findByText(/no sensitive-data reminder/)).toBeInTheDocument()
  })
})
