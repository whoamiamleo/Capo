import { act, renderHook, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { AppRoutes } from './App'
import { coverage, engagements } from './api/endpoints'
import type { AuditEntry } from './api/types'
import { ErrorBoundary } from './components/ErrorBoundary'
import { useCoverageSocket } from './hooks/useCoverageSocket'
import { AuditLogPage } from './pages/AuditLogPage'
import { installFetchMock } from './test/mockFetch'
import { fixtures, hookWrapper, ids, renderWithProviders } from './test/utils'

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function requestedUrls(fetchMock: ReturnType<typeof vi.fn>): string[] {
  return fetchMock.mock.calls.map(([input]) => String(input))
}

describe('every id in an API path is encoded', () => {
  it('cannot steer a request to another endpoint', async () => {
    const fetchMock = installFetchMock([])
    await engagements.get('../users').catch(() => undefined)
    const url = requestedUrls(fetchMock)[0]
    expect(url).toContain('..%2Fusers')
    expect(new URL(url, 'http://x').pathname).toBe('/api/v1/engagements/..%2Fusers')
  })

  it('a board address that is not an engagement id shows not found and calls nothing for it', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: fixtures.user },
    ])
    renderWithProviders(<AppRoutes />, { route: '/engagements/..%2F..%2Fusers' })
    expect(await screen.findByText(/no engagement at this address/i)).toBeInTheDocument()
    expect(requestedUrls(fetchMock).some((u) => u.includes('users'))).toBe(false)
  })
})

describe('reading every page of a list', () => {
  it('falls back to a smaller page when the server caps the page size lower', async () => {
    const rows = Array.from({ length: 300 }, (_, i) => ({
      ...fixtures.coverageItem,
      id: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    }))
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), 'http://x')
      const limit = Number(url.searchParams.get('limit'))
      const skip = Number(url.searchParams.get('skip'))
      if (limit > 200) {
        return new Response(JSON.stringify({ detail: 'limit too large' }), { status: 422 })
      }
      return new Response(JSON.stringify(rows.slice(skip, skip + limit)), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const got = await coverage.list(ids.engagement)
    expect(got).toHaveLength(300)
  })

  it('stops when a full page brings nothing new', async () => {
    const page = Array.from({ length: 500 }, (_, i) => ({
      ...fixtures.coverageItem,
      id: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    }))
    const fetchMock = vi.fn(
      async () =>
        new Response(JSON.stringify(page), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const got = await coverage.list(ids.engagement)
    expect(got).toHaveLength(500)
    expect(fetchMock.mock.calls.length).toBeLessThanOrEqual(2)
  })
})

describe('an error in one screen does not blank the app', () => {
  it('shows a recoverable message', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    function Boom(): JSX.Element {
      throw new Error('kaboom')
    }
    renderWithProviders(
      <ErrorBoundary>
        <Boom />
      </ErrorBoundary>,
    )
    expect(screen.getByRole('alert')).toHaveTextContent(/something went wrong/i)
    expect(screen.getByRole('button', { name: /reload/i })).toBeInTheDocument()
    spy.mockRestore()
  })
})

// --- Live updates ------------------------------------------------------------
const sockets: FakeWebSocket[] = []
class FakeWebSocket {
  onopen: ((ev: Event) => void) | null = null
  onclose: ((ev: CloseEvent) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  constructor(public url: string) {
    sockets.push(this)
  }
  close() {}
}

describe('live updates', () => {
  it('ignores messages that do not have the expected shape', async () => {
    sockets.length = 0
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const { wrapper } = hookWrapper()
    const { result } = renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
    const send = (data: string) =>
      act(() => sockets.at(-1)?.onmessage?.({ data } as MessageEvent))
    send('"just a string"')
    send('null')
    send(JSON.stringify({ event: 'chain.unlocked', data: null }))
    send(JSON.stringify({ event: 'chain.unlocked', data: { source: 'x', suggestions: 'y' } }))
    expect(result.current.chainEvents).toHaveLength(0)
  })

  it('opens the socket at an encoded address', () => {
    sockets.length = 0
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const { wrapper } = hookWrapper()
    renderHook(() => useCoverageSocket('a/b'), { wrapper })
    expect(sockets.at(-1)?.url).toContain('/ws/engagements/a%2Fb/coverage')
  })

  it('reconnects after a policy close when access is still valid (own password change)', async () => {
    sockets.length = 0
    vi.stubGlobal('WebSocket', FakeWebSocket)
    installFetchMock([
      { method: 'GET', url: `/api/v1/engagements/${ids.engagement}`, json: fixtures.engagement },
    ])
    const { wrapper } = hookWrapper()
    renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
    act(() => sockets.at(-1)?.onopen?.(new Event('open')))
    act(() => sockets.at(-1)?.onclose?.({ code: 1008 } as CloseEvent))
    await waitFor(() => expect(sockets.length).toBe(2), { timeout: 4000 })
  })

  it('stays closed after a policy close when access is gone', async () => {
    sockets.length = 0
    vi.stubGlobal('WebSocket', FakeWebSocket)
    installFetchMock([
      { method: 'GET', url: `/api/v1/engagements/${ids.engagement}`, status: 404, json: {} },
    ])
    const { wrapper } = hookWrapper()
    renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
    act(() => sockets.at(-1)?.onclose?.({ code: 1008 } as CloseEvent))
    await new Promise((r) => setTimeout(r, 2500))
    expect(sockets).toHaveLength(1)
  })
})

describe('audit log', () => {
  const entry = (i: number): AuditEntry => ({
    id: `00000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
    event_type: 'login_success',
    actor_user_id: null,
    actor_email: `user${i}@example.com`,
    actor_name: null,
    target_user_id: null,
    target_email: null,
    target_name: null,
    outcome: 'success',
    source_ip: null,
    detail: null,
    created_at: '2026-07-08T12:00:00Z',
  })

  it('loads older records on request', async () => {
    const all = Array.from({ length: 250 }, (_, i) => entry(i))
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = new URL(String(input), 'http://x')
        const skip = Number(url.searchParams.get('skip') ?? 0)
        const limit = Number(url.searchParams.get('limit') ?? 200)
        return new Response(JSON.stringify(all.slice(skip, skip + limit)), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      }),
    )
    const user = userEvent.setup()
    renderWithProviders(<AuditLogPage />)
    expect(await screen.findByText(/\(user0@example\.com\)/)).toBeInTheDocument()
    expect(screen.queryByText(/\(user249@example\.com\)/)).toBeNull()
    await user.click(screen.getByRole('button', { name: /load older records/i }))
    expect(await screen.findByText(/\(user249@example\.com\)/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /load older records/i })).toBeNull()
  })
})
