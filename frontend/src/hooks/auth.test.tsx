import { act, renderHook, waitFor } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { useLogin, useLogout } from './auth'
import { installFetchMock } from '../test/mockFetch'
import { hookWrapper } from '../test/utils'
import { queryKeys } from '../lib/queryClient'

const me = { id: '00000000-0000-4000-8000-000000000001', name: 'Next', role: 'consultant' }

describe('session cache', () => {
  it('signing in drops whatever the previous user of the tab left cached', async () => {
    installFetchMock([{ method: 'POST', url: '/api/v1/auth/login', json: me }])
    const { client, wrapper } = hookWrapper()
    client.setQueryData(['engagements'], [{ id: 'prev-user-engagement' }])
    const { result } = renderHook(() => useLogin(), { wrapper })
    await act(() => result.current.mutateAsync({ email: 'n@example.com', password: 'pw' }))
    expect(client.getQueryData(['engagements'])).toBeUndefined()
    expect(client.getQueryData(queryKeys.me)).toEqual(me)
  })

  it('logging out clears the cache even when the session was already dead', async () => {
    installFetchMock([
      { method: 'POST', url: '/api/v1/auth/logout', status: 401, json: { detail: 'Not authenticated' } },
    ])
    const { client, wrapper } = hookWrapper()
    client.setQueryData(['engagements'], [{ id: 'secret' }])
    client.setQueryData(queryKeys.me, me)
    const { result } = renderHook(() => useLogout(), { wrapper })
    act(() => result.current.mutate())
    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(client.getQueryData(['engagements'])).toBeUndefined()
    expect(client.getQueryData(queryKeys.me) ?? null).toBeNull()
  })
})
