import { vi } from 'vitest'

export interface MockRoute {
  method: string
  /** Matched against the request pathname (string, query ignored) or full URL (RegExp). */
  url: string | RegExp
  status?: number
  json?: unknown
}

/**
 * Install a `fetch` stub that routes by method + path to canned responses.
 * Returns the mock so tests can assert on calls. Unstubbed automatically in the
 * global afterEach.
 */
export function installFetchMock(routes: MockRoute[]) {
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const rawUrl = typeof input === 'string' ? input : input.toString()
    const pathname = new URL(rawUrl, 'http://localhost').pathname
    const method = (init?.method ?? 'GET').toUpperCase()

    const route = routes.find((r) => {
      if (r.method.toUpperCase() !== method) return false
      return typeof r.url === 'string' ? r.url === pathname : r.url.test(rawUrl)
    })

    if (!route) {
      return new Response(JSON.stringify({ detail: `unmocked ${method} ${pathname}` }), {
        status: 501,
        headers: { 'Content-Type': 'application/json' },
      })
    }
    const status = route.status ?? 200
    if (status === 204) return new Response(null, { status })
    return new Response(JSON.stringify(route.json ?? null), {
      status,
      headers: { 'Content-Type': 'application/json' },
    })
  })

  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}
