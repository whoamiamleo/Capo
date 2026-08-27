import { describe, expect, it } from 'vitest'
import { api } from './client'
import { installFetchMock } from '../test/mockFetch'
import { ids } from '../test/utils'

describe('api client', () => {
  it('sends the session cookie (credentials: include) and parses JSON', async () => {
    const fetchMock = installFetchMock([
      { method: 'GET', url: '/api/v1/auth/me', json: { id: ids.user, name: 'Alice' } },
    ])
    const res = await api.get<{ id: string }>('/auth/me')
    expect(res).toEqual({ id: ids.user, name: 'Alice' })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/auth/me',
      expect.objectContaining({ credentials: 'include' }),
    )
  })

  it('serializes JSON bodies on POST', async () => {
    const fetchMock = installFetchMock([
      { method: 'POST', url: '/api/v1/auth/login', json: { id: ids.user } },
    ])
    await api.post('/auth/login', { email: 'a@example.com', password: 'secret' })
    const init = fetchMock.mock.calls[0][1]
    expect(init?.method).toBe('POST')
    expect(JSON.parse(init?.body as string)).toEqual({
      email: 'a@example.com',
      password: 'secret',
    })
  })

  it('throws ApiError carrying status and detail', async () => {
    installFetchMock([
      {
        method: 'GET',
        url: '/api/v1/auth/me',
        status: 401,
        json: { detail: 'Not authenticated' },
      },
    ])
    await expect(api.get('/auth/me')).rejects.toMatchObject({
      name: 'ApiError',
      status: 401,
      message: 'Not authenticated',
    })
  })

  it('returns undefined for 204 responses', async () => {
    installFetchMock([{ method: 'DELETE', url: '/api/v1/coverage-items/x', status: 204 }])
    await expect(api.del('/coverage-items/x')).resolves.toBeUndefined()
  })
})
