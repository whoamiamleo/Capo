import { describe, expect, it } from 'vitest'
import { groupByCategory } from './grouping'
import type { CoverageItem, TestCase } from '../api/types'
import { fixtures } from '../test/utils'

// Two categories where alphabetical order (Authentication < Information) differs
// from methodological order (Information=1 before Authentication=4).
const TC = {
  infoEntry: {
    id: 'aaaaaaaa-0000-4000-8000-000000000001',
    external_id: 'WSTG-INFO-06',
    category: 'Information Gathering',
    category_order: 1,
    order_index: 6,
  },
  infoRecon: {
    id: 'aaaaaaaa-0000-4000-8000-000000000002',
    external_id: 'WSTG-INFO-01',
    category: 'Information Gathering',
    category_order: 1,
    order_index: 1,
  },
  authn: {
    id: 'aaaaaaaa-0000-4000-8000-000000000003',
    external_id: 'WSTG-ATHN-01',
    category: 'Authentication Testing',
    category_order: 4,
    order_index: 1,
  },
} as const

function testCase(partial: (typeof TC)[keyof typeof TC]): TestCase {
  return { ...fixtures.testCase, ...partial }
}

function coverageItem(id: string, testCaseId: string): CoverageItem {
  return { ...fixtures.coverageItem, id, test_case_id: testCaseId }
}

describe('groupByCategory', () => {
  it('orders categories methodologically (explicit order), not alphabetically', () => {
    const map = new Map<string, TestCase>([
      [TC.infoEntry.id, testCase(TC.infoEntry)],
      [TC.infoRecon.id, testCase(TC.infoRecon)],
      [TC.authn.id, testCase(TC.authn)],
    ])
    const items = [
      coverageItem('11111111-0000-4000-8000-000000000001', TC.infoEntry.id),
      coverageItem('11111111-0000-4000-8000-000000000002', TC.infoRecon.id),
      coverageItem('11111111-0000-4000-8000-000000000003', TC.authn.id),
    ]

    const groups = groupByCategory(items, map)

    // Information Gathering (order 1) leads, despite "Authentication" sorting
    // first alphabetically.
    expect(groups.map((g) => g.category)).toEqual([
      'Information Gathering',
      'Authentication Testing',
    ])
    expect(groups[0].category).not.toBe([...groups.map((g) => g.category)].sort()[0])

    // Within Information Gathering, sorted by explicit order_index (INFO-01 before INFO-06).
    expect(groups[0].items.map((i) => i.testCase?.external_id)).toEqual([
      'WSTG-INFO-01',
      'WSTG-INFO-06',
    ])
  })

  it('places items with no loaded test case in an "Other" group last', () => {
    const items = [
      coverageItem(
        '11111111-0000-4000-8000-000000000004',
        'bbbbbbbb-0000-4000-8000-000000000099',
      ),
    ]
    const groups = groupByCategory(items, new Map())
    expect(groups).toHaveLength(1)
    expect(groups[0].category).toBe('Other')
  })
})
