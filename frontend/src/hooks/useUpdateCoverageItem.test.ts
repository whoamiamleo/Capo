import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import { createElement, type ReactNode } from 'react'
import { describe, expect, it, vi } from 'vitest'
import type { CoverageItem } from '../api/types'
import { queryKeys } from '../lib/queryClient'
import { fixtures } from '../test/utils'
import { useUpdateCoverageItem } from './data'

// gcTime Infinity so manually-seeded coverage data is retained between steps,
// exactly like the real board which keeps the coverage query mounted.
function makeWrapper() {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: Infinity },
      mutations: { retry: false },
    },
  })
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client }, children)
  return { client, wrapper }
}

const item = (id: string, flag = false): CoverageItem => ({
  ...fixtures.coverageItem,
  id,
  chaining_flag: flag,
})
const flagOf = (client: QueryClient, eid: string, id: string) =>
  (client.getQueryData(queryKeys.coverage(eid)) as CoverageItem[]).find((i) => i.id === id)
    ?.chaining_flag

/** A fetch stub whose PATCH resolution is controllable per test. */
function controllablePatch(result: 'ok' | 'fail', updated?: CoverageItem) {
  let settle: () => void = () => {}
  const mock = vi.fn((_url: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === 'PATCH') {
      return new Promise<Response>((res) => {
        settle = () =>
          res(
            result === 'ok'
              ? new Response(JSON.stringify(updated ?? {}), {
                  status: 200,
                  headers: { 'Content-Type': 'application/json' },
                })
              : new Response(JSON.stringify({ detail: 'boom' }), {
                  status: 500,
                  headers: { 'Content-Type': 'application/json' },
                }),
          )
      })
    }
    // Any GET (e.g. onSettled reconcile) — return empty; no observer refetches here.
    return Promise.resolve(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
  })
  vi.stubGlobal('fetch', mock)
  return { mock, settle: () => settle() }
}

describe('useUpdateCoverageItem — optimistic Pwned toggle', () => {
  it('flips chaining_flag to true immediately, before the PATCH resolves (pwn)', async () => {
    const eid = 'eng-pwn'
    const { client, wrapper } = makeWrapper()
    client.setQueryData(queryKeys.coverage(eid), [item('a', false)])
    const { settle } = controllablePatch('ok', item('a', true))

    const { result } = renderHook(() => useUpdateCoverageItem(eid), { wrapper })
    result.current.mutate({ id: 'a', patch: { chaining_flag: true } })

    // Optimistic: cache shows true while the request is still in flight.
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(true))
    settle()
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(true))
  })

  it('flips chaining_flag to false immediately, before the PATCH resolves (un-pwn)', async () => {
    const eid = 'eng-unpwn'
    const { client, wrapper } = makeWrapper()
    client.setQueryData(queryKeys.coverage(eid), [item('a', true)])
    const { settle } = controllablePatch('ok', item('a', false))

    const { result } = renderHook(() => useUpdateCoverageItem(eid), { wrapper })
    result.current.mutate({ id: 'a', patch: { chaining_flag: false } })

    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(false))
    settle()
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(false))
  })

  it('rolls back to false when a pwn write fails', async () => {
    const eid = 'eng-pwn-err'
    const { client, wrapper } = makeWrapper()
    client.setQueryData(queryKeys.coverage(eid), [item('a', false)])
    const { settle } = controllablePatch('fail')

    const { result } = renderHook(() => useUpdateCoverageItem(eid), { wrapper })
    result.current.mutate({ id: 'a', patch: { chaining_flag: true } })

    // Applied optimistically...
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(true))
    settle()
    // ...then rolled back on error.
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(false))
  })

  it('rolls back to true when an un-pwn write fails (symmetric)', async () => {
    const eid = 'eng-unpwn-err'
    const { client, wrapper } = makeWrapper()
    client.setQueryData(queryKeys.coverage(eid), [item('a', true)])
    const { settle } = controllablePatch('fail')

    const { result } = renderHook(() => useUpdateCoverageItem(eid), { wrapper })
    result.current.mutate({ id: 'a', patch: { chaining_flag: false } })

    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(false))
    settle()
    await waitFor(() => expect(flagOf(client, eid, 'a')).toBe(true))
  })

  it('tracks in-flight ids per item so rows never cross-interfere', async () => {
    const eid = 'eng-multi'
    const { client, wrapper } = makeWrapper()
    client.setQueryData(queryKeys.coverage(eid), [item('a', false), item('b', false)])

    // Independent controllable PATCH promises per id.
    const settlers: Record<string, () => void> = {}
    const mock = vi.fn((url: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'PATCH') {
        const id = String(url).split('/').pop() as string
        return new Promise<Response>((res) => {
          settlers[id] = () =>
            res(
              new Response(JSON.stringify(item(id, true)), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
              }),
            )
        })
      }
      return Promise.resolve(new Response('[]', { status: 200, headers: { 'Content-Type': 'application/json' } }))
    })
    vi.stubGlobal('fetch', mock)

    const { result } = renderHook(() => useUpdateCoverageItem(eid), { wrapper })
    result.current.mutate({ id: 'a', patch: { chaining_flag: true } })
    result.current.mutate({ id: 'b', patch: { chaining_flag: true } })

    // Both in flight and both optimistically applied — no cross-interference.
    await waitFor(() => {
      expect(result.current.pendingIds.has('a')).toBe(true)
      expect(result.current.pendingIds.has('b')).toBe(true)
    })
    expect(flagOf(client, eid, 'a')).toBe(true)
    expect(flagOf(client, eid, 'b')).toBe(true)

    // Settling A clears only A; B stays pending (B's row not prematurely re-enabled).
    settlers['a']()
    await waitFor(() => {
      expect(result.current.pendingIds.has('a')).toBe(false)
      expect(result.current.pendingIds.has('b')).toBe(true)
    })

    settlers['b']()
    await waitFor(() => expect(result.current.pendingIds.size).toBe(0))
  })
})
