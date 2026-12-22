import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { engagements } from '../api/endpoints'
import type { ChainUnlockedData } from '../api/types'
import { queryKeys } from '../lib/queryClient'

interface SocketState {
  connected: boolean
  /** Most recent chain-unlocked events (newest first), for a live banner. */
  chainEvents: ChainUnlockedData[]
}

/** Close code the server uses when a session or membership is no longer valid. */
const POLICY_VIOLATION = 1008
const BASE_DELAY_MS = 1_000
const MAX_DELAY_MS = 30_000
/** Reconnects allowed after policy closes, until a connection stays open. */
const MAX_POLICY_RETRIES = 3

/** Exponential backoff with ±20% jitter, so a restarted server is not hit by
 * every client at the same instant. attempt 0 → ~1s, then 2s, 4s … capped. */
function reconnectDelay(attempt: number): number {
  const base = Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** attempt)
  return Math.round(base * (0.8 + 0.4 * Math.random()))
}

function socketUrl(engagementId: string): string {
  const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
  const id = encodeURIComponent(engagementId)
  return `${proto}//${window.location.host}/ws/engagements/${id}/coverage`
}

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v)

const isChainNode = (v: unknown): boolean =>
  isObject(v) && typeof v.coverage_item_id === 'string' && typeof v.name === 'string'

/** A chain.unlocked payload the banner can render, or null. Socket data is
 * checked before use, never trusted as typed. */
function chainData(v: unknown): ChainUnlockedData | null {
  if (!isObject(v) || !isChainNode(v.source) || !Array.isArray(v.suggestions)) return null
  if (!v.suggestions.every(isChainNode)) return null
  return v as unknown as ChainUnlockedData
}

/**
 * Subscribe to the engagement's coverage channel. The API stays authoritative:
 * incoming events invalidate the relevant queries (which refetch), so the UI
 * never trusts socket payloads as state. chain.unlocked events are also kept
 * locally to drive the live chain-suggestion banner.
 */
export function useCoverageSocket(
  engagementId: string | undefined,
  { enabled = true }: { enabled?: boolean } = {},
): SocketState {
  const qc = useQueryClient()
  const [connected, setConnected] = useState(false)
  const [chainEvents, setChainEvents] = useState<ChainUnlockedData[]>([])
  const reconnectRef = useRef<ReturnType<typeof setTimeout>>()

  useEffect(() => {
    if (!engagementId || !enabled) return
    let closed = false
    let ws: WebSocket | null = null
    let attempt = 0
    let policyRetries = 0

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
      ws.onopen = () => {
        attempt = 0
        policyRetries = 0
        setConnected(true)
      }
      ws.onclose = (ev) => {
        setConnected(false)
        if (closed) return
        // A dropped socket may mean access was lost (the server refuses the
        // handshake without saying why), so recheck it. If it is gone, the page
        // shows that and disables this hook, which ends the retries.
        qc.invalidateQueries({ queryKey: queryKeys.engagement(engagementId) })
        if (ev.code === POLICY_VIOLATION) {
          // The server ended this session's socket. That may mean access is
          // gone, or only that this session was replaced (changing your own
          // password signs the old cookie out and issues a new one). Reconnect
          // only if the engagement still answers, a bounded number of times.
          if (policyRetries >= MAX_POLICY_RETRIES) return
          policyRetries += 1
          engagements.get(engagementId).then(
            () => {
              if (!closed) reconnectRef.current = setTimeout(connect, reconnectDelay(0))
            },
            () => undefined,
          )
          return
        }
        reconnectRef.current = setTimeout(connect, reconnectDelay(attempt))
        attempt += 1
      }
      ws.onmessage = (event) => {
        let msg: unknown
        try {
          msg = JSON.parse(event.data)
        } catch {
          return
        }
        if (!isObject(msg) || typeof msg.event !== 'string') return
        switch (msg.event) {
          case 'coverage_item.created':
          case 'coverage_item.updated':
          case 'coverage_item.deleted':
          case 'coverage.bootstrapped':
            invalidateCoverage()
            break
          case 'chain.unlocked': {
            // Chain suggestions are derived client-side from the chain graph and
            // the coverage items (which coverage_item.updated already refreshes),
            // and pwning creates no rows — so this event is a banner only.
            const data = chainData(msg.data)
            if (data) setChainEvents((prev) => [data, ...prev].slice(0, 5))
            break
          }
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
  }, [engagementId, enabled, qc])

  return { connected, chainEvents }
}
