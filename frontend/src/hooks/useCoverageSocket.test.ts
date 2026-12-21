import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useCoverageSocket } from './useCoverageSocket'
import { fixtures, hookWrapper, ids } from '../test/utils'

const sockets: FakeWebSocket[] = []

class FakeWebSocket {
  onopen: ((ev: Event) => void) | null = null
  onclose: ((ev: Event) => void) | null = null
  onmessage: ((ev: MessageEvent) => void) | null = null
  closed = false
  constructor(public url: string) {
    sockets.push(this)
  }
  close() {
    this.closed = true
  }
}

const lastSocket = () => sockets.at(-1)

beforeEach(() => {
  sockets.length = 0
})

describe('useCoverageSocket', () => {
  it('surfaces chain.unlocked as a banner event only (no query invalidation)', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const { wrapper, client } = hookWrapper()
    const invalidate = vi.spyOn(client, 'invalidateQueries')

    const { result } = renderHook(() => useCoverageSocket(ids.engagement), { wrapper })

    act(() => lastSocket()?.onopen?.(new Event('open')))
    await waitFor(() => expect(result.current.connected).toBe(true))

    act(() =>
      lastSocket()?.onmessage?.({
        data: JSON.stringify({
          event: 'chain.unlocked',
          engagement_id: ids.engagement,
          data: { source: fixtures.chainSource, suggestions: [fixtures.suggestion] },
        }),
      } as MessageEvent),
    )

    await waitFor(() => expect(result.current.chainEvents).toHaveLength(1))
    expect(result.current.chainEvents[0].suggestions[0].external_id).toBe('WSTG-ATHZ-03')
    // The chain tree is derived from coverage items client-side, so this event
    // drives the banner only — it must NOT invalidate queries.
    expect(invalidate).not.toHaveBeenCalled()
  })

  it('invalidates coverage queries on a coverage_item.updated event', async () => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const { wrapper, client } = hookWrapper()
    const invalidate = vi.spyOn(client, 'invalidateQueries')

    renderHook(() => useCoverageSocket(ids.engagement), { wrapper })

    act(() =>
      lastSocket()?.onmessage?.({
        data: JSON.stringify({
          event: 'coverage_item.updated',
          engagement_id: ids.engagement,
          data: fixtures.coverageItem,
        }),
      } as MessageEvent),
    )

    await waitFor(() => expect(invalidate).toHaveBeenCalled())
  })

  it('coalesces a burst of coverage events into a single refetch (debounced)', () => {
    vi.useFakeTimers()
    try {
      vi.stubGlobal('WebSocket', FakeWebSocket)
      const { wrapper, client } = hookWrapper()
      const invalidate = vi.spyOn(client, 'invalidateQueries')
      renderHook(() => useCoverageSocket(ids.engagement), { wrapper })

      const fire = (event: string) =>
        act(() =>
          lastSocket()?.onmessage?.({
            data: JSON.stringify({ event, engagement_id: ids.engagement, data: fixtures.coverageItem }),
          } as MessageEvent),
        )

      // One dense Pwn arrives as an updated + several created events in a burst.
      fire('coverage_item.updated')
      fire('coverage_item.created')
      fire('coverage_item.created')
      fire('coverage_item.created')

      // Nothing yet — the trailing debounce window has not elapsed.
      expect(invalidate).not.toHaveBeenCalled()

      act(() => vi.advanceTimersByTime(250))
      // A single coalesced flush → coverage + summary only (2 calls), not 2 per event.
      expect(invalidate).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('connects to the engagement-scoped coverage channel', () => {
    vi.stubGlobal('WebSocket', FakeWebSocket)
    const { wrapper } = hookWrapper()
    renderHook(() => useCoverageSocket(ids.engagementAlt), { wrapper })
    expect(lastSocket()?.url).toContain(`/ws/engagements/${ids.engagementAlt}/coverage`)
  })

  describe('reconnecting', () => {
    const closeWith = (code: number) =>
      act(() => lastSocket()?.onclose?.({ code } as CloseEvent))

    it('backs off exponentially while the server stays unreachable, capped at 30s', () => {
      vi.useFakeTimers()
      vi.spyOn(Math, 'random').mockReturnValue(0.5) // no jitter
      try {
        vi.stubGlobal('WebSocket', FakeWebSocket)
        const { wrapper } = hookWrapper()
        renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
        const expected = [1000, 2000, 4000, 8000, 16000, 30000, 30000]
        for (const delay of expected) {
          const before = sockets.length
          closeWith(1006)
          act(() => vi.advanceTimersByTime(delay - 1))
          expect(sockets.length).toBe(before)
          act(() => vi.advanceTimersByTime(1))
          expect(sockets.length).toBe(before + 1)
        }
      } finally {
        vi.useRealTimers()
        vi.restoreAllMocks()
      }
    })

    it('starts over at a short delay once a connection succeeds', () => {
      vi.useFakeTimers()
      vi.spyOn(Math, 'random').mockReturnValue(0.5)
      try {
        vi.stubGlobal('WebSocket', FakeWebSocket)
        const { wrapper } = hookWrapper()
        renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
        closeWith(1006)
        act(() => vi.advanceTimersByTime(1000))
        closeWith(1006)
        act(() => vi.advanceTimersByTime(2000))
        act(() => lastSocket()?.onopen?.(new Event('open')))
        const before = sockets.length
        closeWith(1006)
        act(() => vi.advanceTimersByTime(1000))
        expect(sockets.length).toBe(before + 1)
      } finally {
        vi.useRealTimers()
        vi.restoreAllMocks()
      }
    })

    it('stops reconnecting when the server revokes access, and rechecks access', () => {
      vi.useFakeTimers()
      try {
        vi.stubGlobal('WebSocket', FakeWebSocket)
        const { wrapper, client } = hookWrapper()
        const invalidate = vi.spyOn(client, 'invalidateQueries')
        renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
        act(() => lastSocket()?.onopen?.(new Event('open')))
        const before = sockets.length
        closeWith(1008)
        act(() => vi.advanceTimersByTime(120_000))
        expect(sockets.length).toBe(before)
        expect(invalidate).toHaveBeenCalledWith({ queryKey: ['engagement', ids.engagement] })
      } finally {
        vi.useRealTimers()
      }
    })

    it('rechecks access after a dropped connection, so lost access is noticed', () => {
      vi.stubGlobal('WebSocket', FakeWebSocket)
      const { wrapper, client } = hookWrapper()
      const invalidate = vi.spyOn(client, 'invalidateQueries')
      renderHook(() => useCoverageSocket(ids.engagement), { wrapper })
      closeWith(1006)
      expect(invalidate).toHaveBeenCalledWith({ queryKey: ['engagement', ids.engagement] })
    })

    it('opens no socket while disabled', () => {
      vi.stubGlobal('WebSocket', FakeWebSocket)
      const { wrapper } = hookWrapper()
      renderHook(() => useCoverageSocket(ids.engagement, { enabled: false }), { wrapper })
      expect(sockets).toHaveLength(0)
    })
  })
})
