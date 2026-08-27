import { screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '../App'
import type { CoverageItem } from '../api/types'
import { fixtures, ids, renderWithProviders } from '../test/utils'

class FakeWebSocket {
  onopen: ((ev: Event) => void) | null = null
  onclose: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  constructor(public url: string) {}
  close() {}
}

const PRIV = 'Testing for Privilege Escalation'

// WSTG-ATHZ-04 chains to WSTG-ATHZ-03.
const tcSource = {
  ...fixtures.testCase,
  chained_test_cases: [
    {
      id: ids.testCasePriv,
      external_id: 'WSTG-ATHZ-03',
      category: 'Authorization',
      name: PRIV,
      base_priority: 'critical' as const,
      rationale: 'because',
    },
  ],
}
const tcTarget = {
  ...fixtures.testCase,
  id: ids.testCasePriv,
  external_id: 'WSTG-ATHZ-03',
  name: PRIV,
  order_index: 3,
  chained_test_cases: [],
}
const source = (pwned: boolean): CoverageItem => ({ ...fixtures.coverageItem, chaining_flag: pwned })
const target: CoverageItem = {
  ...fixtures.coverageItem,
  id: ids.itemPriv,
  test_case_id: ids.testCasePriv,
}

/**
 * A stateful fetch stub mirroring the backend: PATCHing the source's
 * chaining_flag only ever changes THAT row — pwning creates nothing and prunes
 * nothing, so the item set is constant. `patchBodies` records every write so the
 * test can assert no duplicate/opposite writes were issued.
 */
function installStatefulBoard() {
  const items: CoverageItem[] = [source(false), target]
  const patchBodies: Array<Record<string, unknown>> = []
  const j = (d: unknown, status = 200) =>
    new Response(JSON.stringify(d), { status, headers: { 'Content-Type': 'application/json' } })

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://localhost').pathname
    const method = (init?.method ?? 'GET').toUpperCase()
    if (method === 'GET' && path === '/api/v1/auth/me') return j(fixtures.user)
    if (method === 'GET' && path === '/api/v1/instance') return j({ company: null })
    if (method === 'GET' && path === '/api/v1/notes-policy')
      return j({ version: '1', text: 'p', reminder: 'r', enabled: true, acknowledged: true })
    if (method === 'GET' && path === `/api/v1/engagements/${ids.engagement}/members`) return j([])
    if (method === 'GET' && path === `/api/v1/engagements/${ids.engagement}`) return j(fixtures.engagement)
    if (method === 'GET' && path === '/api/v1/coverage-items') return j(items)
    if (method === 'GET' && path === `/api/v1/engagements/${ids.engagement}/coverage-summary`)
      return j(fixtures.summary)
    if (method === 'GET' && path === '/api/v1/test-cases') return j([tcSource, tcTarget])
    if (method === 'GET' && path === '/api/v1/methodologies') return j([fixtures.methodology])
    if (method === 'PATCH' && path === `/api/v1/coverage-items/${ids.itemIdor}`) {
      const body = JSON.parse(String(init?.body ?? '{}'))
      patchBodies.push(body)
      const idx = items.findIndex((i) => i.id === ids.itemIdor)
      const src = { ...items[idx]!, ...body }
      items[idx] = src
      return j(src)
    }
    return j({ detail: `unmocked ${method} ${path}` }, 501)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { patchBodies }
}

// The source card's own Pwned checkbox. Its suggestions list holds pointers only,
// so this is the sole checkbox inside the card.
const sourcePwned = () => {
  const row = document.getElementById(`board-item-${ids.itemIdor}`) as HTMLElement
  return within(row).getAllByRole('checkbox', { name: /Pwned/ })[0]
}
// The target's single card, which exists at all times regardless of the chain.
const targetCard = () => document.getElementById(`board-item-${ids.itemPriv}`)
// What the source suggests (absent entirely until it is pwned).
const suggestions = () => screen.queryByTestId('chain-suggestions')

describe('CoverageBoardPage — Pwned toggle reliability (end-to-end state-sync)', () => {
  beforeEach(() => vi.stubGlobal('WebSocket', FakeWebSocket))

  it('pwn reveals suggestions, un-pwn hides them, with no duplicate/opposite writes', async () => {
    const { patchBodies } = installStatefulBoard()
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })
    // Before: the target already has its one card (it always does); the source is
    // not pwned, so it suggests nothing.
    await waitFor(() => expect(targetCard()).toBeTruthy())
    expect(sourcePwned()).not.toBeChecked()
    expect(suggestions()).toBeNull()

    // PWN → checkbox reflects instantly and the source now suggests the target.
    await user.click(sourcePwned())
    await waitFor(() => expect(sourcePwned()).toBeChecked())
    await waitFor(() => expect(suggestions()).toBeTruthy())
    expect(within(suggestions() as HTMLElement).getByText('Chain suggestions')).toBeInTheDocument()

    // UN-PWN → checkbox clears and the suggestions go away. Throughout, the
    // target's card never appeared or disappeared: pwning creates no rows.
    await user.click(sourcePwned())
    await waitFor(() => expect(sourcePwned()).not.toBeChecked())
    await waitFor(() => expect(suggestions()).toBeNull())
    expect(targetCard()).toBeTruthy()
    expect(document.querySelectorAll(`[id="board-item-${ids.itemPriv}"]`)).toHaveLength(1)

    // Exactly the two intended writes — no duplicate or opposite writes.
    expect(patchBodies).toEqual([{ chaining_flag: true }, { chaining_flag: false }])
  })

  it('ignores a second click while the first toggle is in flight (no double-write)', async () => {
    // Controllable PATCH that stays pending, so the row remains disabled.
    let settle: () => void = () => {}
    const patchCount = { n: 0 }
    const j = (d: unknown, s = 200) =>
      new Response(JSON.stringify(d), { status: s, headers: { 'Content-Type': 'application/json' } })
    const items = [source(false), target]
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const path = new URL(String(input), 'http://localhost').pathname
        const method = (init?.method ?? 'GET').toUpperCase()
        if (method === 'PATCH') {
          patchCount.n += 1
          return new Promise<Response>((res) => {
            settle = () => res(j({ ...items[0], chaining_flag: true }))
          })
        }
        if (path === '/api/v1/auth/me') return j(fixtures.user)
        if (path === '/api/v1/instance') return j({ company: null })
        if (path === '/api/v1/notes-policy')
          return j({ version: '1', text: 'p', reminder: 'r', enabled: true, acknowledged: true })
        if (path === `/api/v1/engagements/${ids.engagement}/members`) return j([])
        if (path === `/api/v1/engagements/${ids.engagement}`) return j(fixtures.engagement)
        if (path === '/api/v1/coverage-items') return j(items)
        if (path === `/api/v1/engagements/${ids.engagement}/coverage-summary`) return j(fixtures.summary)
        if (path === '/api/v1/test-cases') return j([tcSource, tcTarget])
        if (path === '/api/v1/methodologies') return j([fixtures.methodology])
        return j({ detail: 'unmocked' }, 501)
      }),
    )

    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    await screen.findByRole('heading', { name: 'AcmeCorp' })

    await user.click(sourcePwned())
    // Row is now disabled while the write is in flight.
    await waitFor(() => expect(sourcePwned()).toBeDisabled())
    // A second click on the disabled control fires no event.
    await user.click(sourcePwned()).catch(() => {})
    expect(patchCount.n).toBe(1)
    settle()
  })
})
