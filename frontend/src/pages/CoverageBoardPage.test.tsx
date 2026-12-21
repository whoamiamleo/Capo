import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from '../App'
import type { CoverageItem, User } from '../api/types'
import { installFetchMock, type MockRoute } from '../test/mockFetch'
import { fixtures, ids, renderWithProviders } from '../test/utils'

class FakeWebSocket {
  onopen: ((ev: Event) => void) | null = null
  onclose: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  constructor(public url: string) {}
  close() {}
}

// A second source that ALSO chains to WSTG-ATHZ-03 — the multi-source case that
// used to produce a duplicate card.
const ids2 = {
  testCaseSess: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
  itemSess: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
}

const REASON =
  "An IDOR that exposes another user's objects frequently enables privilege escalation."
const OTHER_REASON = 'A hijacked session reaches the same escalation for a different reason.'

const privRef = (rationale: string) => ({
  id: ids.testCasePriv,
  external_id: 'WSTG-ATHZ-03',
  category: 'Authorization',
  name: 'Testing for Privilege Escalation',
  base_priority: 'critical' as const,
  rationale,
})

// WSTG-ATHZ-04 (source) → WSTG-ATHZ-03.
const tcSource = { ...fixtures.testCase, chained_test_cases: [privRef(REASON)] }
// WSTG-ATHZ-03: the shared target, chaining nowhere itself.
const tcTarget = {
  ...fixtures.testCase,
  id: ids.testCasePriv,
  external_id: 'WSTG-ATHZ-03',
  name: 'Testing for Privilege Escalation',
  order_index: 3,
  chained_test_cases: [],
}
// WSTG-SESS-02: a SECOND source of the same target.
const tcSource2 = {
  ...fixtures.testCase,
  id: ids2.testCaseSess,
  external_id: 'WSTG-SESS-02',
  name: 'Testing for Session Hijacking',
  order_index: 9,
  chained_test_cases: [privRef(OTHER_REASON)],
}

const source = (pwned: boolean): CoverageItem => ({
  ...fixtures.coverageItem, // id ids.itemIdor, tc testCaseIdor
  chaining_flag: pwned,
})
const target: CoverageItem = {
  ...fixtures.coverageItem,
  id: ids.itemPriv,
  test_case_id: ids.testCasePriv,
}
const source2 = (pwned: boolean): CoverageItem => ({
  ...fixtures.coverageItem,
  id: ids2.itemSess,
  test_case_id: ids2.testCaseSess,
  chaining_flag: pwned,
})

function mockBoard(items: CoverageItem[], extra: MockRoute[] = [], me: User = fixtures.user) {
  return installFetchMock([
    { method: 'GET', url: '/api/v1/auth/me', json: me },
    { method: 'GET', url: '/api/v1/instance', json: { company: null } },
    {
      method: 'GET',
      url: '/api/v1/notes-policy',
      json: { version: '1', text: 'p', reminder: 'r', enabled: true, acknowledged: true },
    },
    { method: 'GET', url: `/api/v1/engagements/${ids.engagement}/members`, json: [] },
    { method: 'GET', url: `/api/v1/engagements/${ids.engagement}`, json: fixtures.engagement },
    { method: 'GET', url: '/api/v1/coverage-items', json: items },
    {
      method: 'GET',
      url: `/api/v1/engagements/${ids.engagement}/coverage-summary`,
      json: fixtures.summary,
    },
    { method: 'GET', url: '/api/v1/test-cases', json: [tcSource, tcTarget, tcSource2] },
    { method: 'GET', url: '/api/v1/methodologies', json: [fixtures.methodology] },
    ...extra,
  ])
}

const card = (itemId: string) => document.getElementById(`board-item-${itemId}`)

describe('CoverageBoardPage — one card per test case', () => {
  beforeEach(() => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    Element.prototype.scrollIntoView = vi.fn()
  })

  it('a chained-to test case is ONE card, not a copy under its source', async () => {
    mockBoard([source(true), target])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    expect(await screen.findByRole('heading', { name: 'AcmeCorp' })).toBeInTheDocument()

    // Exactly one card each, and the target's is NOT inside its source's.
    expect(card(ids.itemIdor)).toBeTruthy()
    expect(card(ids.itemPriv)).toBeTruthy()
    expect(card(ids.itemIdor)!.contains(card(ids.itemPriv)!)).toBe(false)

    // The target's name appears twice and only twice: its own card title, and the
    // pointer to it in the source's suggestion list.
    expect(screen.getAllByText('Testing for Privilege Escalation')).toHaveLength(2)
    const suggestion = screen.getByTestId('chain-suggestion')
    expect(within(suggestion).getByText('Testing for Privilege Escalation')).toBeInTheDocument()

    // Exactly one Pwned checkbox per test case — i.e. one state each.
    expect(screen.getAllByRole('checkbox', { name: /Pwned/ })).toHaveLength(2)
  })

  it('a target chained from TWO sources still has ONE card, in BOTH suggestion lists', async () => {
    // The regression this model exists to kill: WSTG-ATHZ-03 is reachable from
    // both WSTG-ATHZ-04 and WSTG-SESS-02, and must not become two cards.
    mockBoard([source(true), source2(true), target])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })

    // ONE card for the shared target…
    const targetCards = document.querySelectorAll(`[id="board-item-${ids.itemPriv}"]`)
    expect(targetCards).toHaveLength(1)
    // …and one Pwned control for it, i.e. exactly one state.
    expect(screen.getAllByRole('checkbox', { name: /Pwned/ })).toHaveLength(3) // 3 test cases

    // …suggested by BOTH sources, each with its OWN edge rationale.
    const fromIdor = within(card(ids.itemIdor)!).getByTestId('chain-suggestion')
    const fromSess = within(card(ids2.itemSess)!).getByTestId('chain-suggestion')
    expect(within(fromIdor).getByTestId('chain-why')).toHaveTextContent(REASON)
    expect(within(fromSess).getByTestId('chain-why')).toHaveTextContent(OTHER_REASON)

    // …and both point at the SAME single card.
    const user = userEvent.setup()
    await user.click(within(fromSess).getByRole('button', { name: 'Go to WSTG-ATHZ-03' }))
    expect(card(ids.itemPriv)).toHaveClass('jump-flash')
    card(ids.itemPriv)!.classList.remove('jump-flash')

    await user.click(within(fromIdor).getByRole('button', { name: 'Go to WSTG-ATHZ-03' }))
    expect(card(ids.itemPriv)).toHaveClass('jump-flash')
  })

  it('shows no suggestions until a finding is pwned', async () => {
    mockBoard([source(false), target])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(screen.queryByTestId('chain-suggestions')).toBeNull()
    // The target is still its own card — chains reveal, they do not create.
    expect(card(ids.itemPriv)).toBeTruthy()
  })

  it('shows no suggestions on a pwned finding that chains nowhere', async () => {
    mockBoard([source(false), { ...target, chaining_flag: true }])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(screen.queryByTestId('chain-suggestions')).toBeNull()
  })

  it('Go to navigates to the suggested test case’s single card', async () => {
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    mockBoard([source(true), target])
    const user = userEvent.setup()
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(card(ids.itemPriv)).not.toHaveClass('jump-flash')

    await user.click(await screen.findByRole('button', { name: 'Go to WSTG-ATHZ-03' }))

    expect(card(ids.itemPriv)).toHaveClass('jump-flash')
    expect(scrollIntoView).toHaveBeenCalledTimes(1)
    expect(scrollIntoView.mock.contexts[0]).toBe(card(ids.itemPriv))
  })

  it('carries no provenance anywhere on the board', async () => {
    mockBoard([source(true), source2(true), target])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })

    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(screen.queryByTestId('chain-trail')).toBeNull()
    expect(screen.queryByText(/Reached via/)).toBeNull()
    expect(screen.queryByRole('button', { name: /^Back to / })).toBeNull()
    // Nor any way to delete a card: every card is a methodology test case.
    expect(screen.queryByRole('button', { name: /^Delete WSTG/ })).toBeNull()
  })

  it('displays the engagement type in the header', async () => {
    // fixtures.engagement.engagement_type is 'web_app' → label "Web App".
    mockBoard([source(false)])
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(screen.getByTestId('engagement-type')).toHaveTextContent('Web App')
  })

  it('shows the engagement delete control to the owner', async () => {
    mockBoard([source(false)]) // fixtures.user is the owner (created_by)
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    expect(await screen.findByRole('button', { name: 'Delete engagement' })).toBeInTheDocument()
  })

  it('hides the engagement delete control from a non-owner consultant', async () => {
    mockBoard([source(false)], [], {
      ...fixtures.user,
      id: 'not-the-owner',
      role: 'consultant',
    })
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    await screen.findByRole('heading', { name: 'AcmeCorp' })
    expect(screen.queryByRole('button', { name: 'Delete engagement' })).toBeNull()
  })

  it('offers bootstrap to the owner', async () => {
    mockBoard([]) // fixtures.user is the owner (created_by)
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    expect(await screen.findByRole('button', { name: 'Bootstrap coverage' })).toBeInTheDocument()
  })

  it('does not offer bootstrap to a plain member, and says who can', async () => {
    mockBoard([], [], { ...fixtures.user, id: 'not-the-owner', role: 'consultant' })
    renderWithProviders(<AppRoutes />, { route: `/engagements/${ids.engagement}` })
    expect(await screen.findByText(/ask an engagement manager/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Bootstrap coverage' })).toBeNull()
  })
})
