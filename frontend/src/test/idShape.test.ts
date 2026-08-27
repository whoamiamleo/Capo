import { describe, expect, it } from 'vitest'
import { fixtures, ids } from './utils'

// Entity ids are server-generated UUIDs in the model. This guard keeps the test
// mock data faithful to that contract so non-UUID ids (e.g. "u-1") can't creep
// back in. `external_id` (WSTG-…) is a domain identifier, not an entity id.
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

const EXPLICIT_ID_KEYS = new Set(['id', 'assigned_to'])
const isEntityIdKey = (key: string) =>
  EXPLICIT_ID_KEYS.has(key) || (key.endsWith('_id') && key !== 'external_id')

function collectViolations(value: unknown, path: string, out: string[]): void {
  if (Array.isArray(value)) {
    value.forEach((item, i) => collectViolations(item, `${path}[${i}]`, out))
  } else if (value && typeof value === 'object') {
    for (const [key, child] of Object.entries(value)) {
      const childPath = `${path}.${key}`
      if (isEntityIdKey(key) && typeof child === 'string' && !UUID.test(child)) {
        out.push(`${childPath} = ${JSON.stringify(child)}`)
      }
      collectViolations(child, childPath, out)
    }
  }
}

describe('entity-id shape guard', () => {
  it('every entity id in the test fixtures is a UUID (external_id excepted)', () => {
    const violations: string[] = []
    collectViolations(fixtures, 'fixtures', violations)
    expect(violations).toEqual([])
  })

  it('every centralized id constant is a UUID', () => {
    for (const [name, value] of Object.entries(ids)) {
      expect(value, name).toMatch(UUID)
    }
  })
})
