import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import type { ChainUnlockedData, CoverageEvent } from '../api/types'
import { queryKeys } from '../lib/queryClient'

interface SocketState {
  connected: boolean
  /** Most recent chain-unlocked events (newest first), for a live banner. */
  chainEvents: ChainUnlockedData[]
}

function socketUrl(engagementId: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  return `${proto}//${window.location.host}/ws/engagements/${engagementId}/coverage`
}

/**
 * Subscribe to the engagement's coverage channel. The API stays authoritative:
 * incoming events invalidate the relevant queries (which refetch), so the UI
 * never trusts socket payloads as state. chain.unlocked events are also kept
 * locally to drive the live chain-suggestion banner.
 */
export function useCoverageSocket(engagementId: string | undefined): SocketState {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [chainEvents, setChainEvents] = useState<ChainUnlockedData[]>([])
  const reconnectRef = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => {
    if (!engagementId) return
    let closed = false
    let ws: WebSocket | null = null

    // Coalesce a burst of events (one dense Pwn emits updated + several created
    // + chain.unlocked) into a single trailing refetch, so the board reconciles
    // once instead of N times — removing the densification-driven refetch storm.
    let invalidateTimer: ReturnType<typeof setTimeout> | undefined
    const invalidateCoverage = () => {
      if (invalidateTimer) clearTimeout(invalidateTimer)
      invalidateTimer = setTimeout(() => {
        qc.invalidateQueries({ queryKey: queryKeys.coverage(engagementId) })
        qc.invalidateQueries({ queryKey: queryKeys.summary(engagementId) })
      }, 200)
    }

    const connect = () => {
      ws = new WebSocket(socketUrl(engagementId))
      ws.onopen = () => setConnected(true)
      ws.onclose = () => {
        setConnected(false)
        if (!closed) reconnectRef.current = setTimeout(connect, 2_000)
      }
      ws.onmessage = (event) => {
        let msg: CoverageEvent
        try {
          msg = JSON.parse(event.data) as CoverageEvent
        } catch {
          return
        }
        switch (msg.event) {
          case 'coverage_item.created':
          case 'coverage_item.updated':
          case 'coverage_item.deleted':
          case 'coverage.bootstrapped':
            invalidateCoverage()
            break
          case 'chain.unlocked':
            // Chain suggestions are derived client-side from the chain graph and
            // the coverage items (which coverage_item.updated already refreshes),
            // and pwning creates no rows — so this event is a banner only.
            setChainEvents((prev) => [msg.data, ...prev].slice(0, 5))
            break
          case 'connected':
            break
        }
      }
    }

    connect()
    return () => {
      closed = true
      if (reconnectRef.current) clearTimeout(reconnectRef.current)
      if (invalidateTimer) clearTimeout(invalidateTimer)
      ws?.close()
    }
  }, [engagementId, qc])

  return { connected, chainEvents }
}
