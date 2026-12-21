import { describe, expect, it } from 'vitest'
import { catalogue, coverage, engagements } from './endpoints'
import { installFetchMock } from '../test/mockFetch'

const rows = (from: number, n: number) =>
  Array.from({ length: n }, (_, i) => ({ id: `row-${from + i}` }))

// The server caps one page at 500. Lists the UI treats as complete must page
// through, or a big engagement or catalogue silently loses rows.
describe('list endpoints read every page', () => {
  const cases = [
    ['test cases', '/api/v1/test-cases', () => catalogue.testCases()],
    ['coverage items', '/api/v1/coverage-items', () => coverage.list('eng-1')],
    ['engagements', '/api/v1/engagements', () => engagements.list()],
    ['methodologies', '/api/v1/methodologies', () => catalogue.methodologies()],
  ] as const

  for (const [name, path, call] of cases) {
    it(`returns all ${name} past one page`, async () => {
      const fetchMock = installFetchMock([
        { method: 'GET', url: new RegExp(`${path}\\?.*skip=0(&|$)`), json: rows(0, 500) },
        { method: 'GET', url: new RegExp(`${path}\\?.*skip=500(&|$)`), json: rows(500, 500) },
        { method: 'GET', url: new RegExp(`${path}\\?.*skip=1000(&|$)`), json: rows(1000, 7) },
      ])
      const result = (await call()) as { id: string }[]
      expect(result).toHaveLength(1007)
      expect(new Set(result.map((r) => r.id)).size).toBe(1007)
      expect(fetchMock).toHaveBeenCalledTimes(3)
    })
  }

  it('drops a row that shifted onto the next page while paging', async () => {
    installFetchMock([
      { method: 'GET', url: /skip=0(&|$)/, json: rows(0, 500) },
      { method: 'GET', url: /skip=500(&|$)/, json: [{ id: 'row-499' }, ...rows(500, 3)] },
    ])
    const result = await catalogue.testCases()
    expect(result).toHaveLength(503)
  })
})
