import { describe, expect, it } from 'vitest'
import type { CoverageItem, TestCase, TestCaseRef } from '../api/types'
import { chainSuggestionsFor, indexItemsByTestCase } from './chain'

function tc(id: string, chained: TestCaseRef[] = []): TestCase {
  return {
    id,
    external_id: id.toUpperCase(),
    methodology_id: 'm',
    category: 'Cat',
    category_order: 1,
    order_index: 1,
    name: `Test ${id}`,
    description: null,
    reference_url: null,
    base_priority: 'high',
    compliance_mappings: {},
    chained_test_cases: chained,
    created_at: '',
    updated_at: '',
  }
}

function ref(id: string, rationale: string | null = 'because'): TestCaseRef {
  return {
    id,
    external_id: id.toUpperCase(),
    category: 'Cat',
    name: `Test ${id}`,
    base_priority: 'high',
    rationale,
  }
}

function item(id: string, testCaseId: string): CoverageItem {
  return {
    id,
    engagement_id: 'e',
    test_case_id: testCaseId,
    assigned_to: null,
    status: 'not_started',
    notes: null,
    adjusted_priority: null,
    chaining_flag: false,
    linked_coverage_items: [],
    timestamp: '',
    created_at: '',
    updated_at: '',
  }
}

describe('indexItemsByTestCase — one card per test case', () => {
  it('maps each test case to its single card', () => {
    const items = [item('card-a', 'a'), item('card-b', 'b')]
    const idx = indexItemsByTestCase(items)
    expect(idx.get('a')!.id).toBe('card-a')
    expect(idx.get('b')!.id).toBe('card-b')
    expect(idx.size).toBe(2)
  })
})

describe('chainSuggestionsFor — a Pwned finding points at existing cards', () => {
  it('resolves each outgoing edge to the target’s card, in authored order', () => {
    const source = tc('a', [ref('b', 'b reason'), ref('c', 'c reason')])
    const idx = indexItemsByTestCase([item('card-a', 'a'), item('card-b', 'b'), item('card-c', 'c')])

    const suggestions = chainSuggestionsFor(source, idx)
    expect(suggestions.map((s) => s.item.id)).toEqual(['card-b', 'card-c'])
    expect(suggestions.map((s) => s.ref.rationale)).toEqual(['b reason', 'c reason'])
  })

  it('a target chained from TWO sources is ONE card, suggested by both', () => {
    // The whole point of the model: b is reachable from a and from c, so it shows
    // up in both suggestion lists — but there is exactly one b card, with one
    // state, and both suggestions point at it.
    const a = tc('a', [ref('b', 'reached from a')])
    const c = tc('c', [ref('b', 'reached from c')])
    const cardB = item('card-b', 'b')
    const idx = indexItemsByTestCase([item('card-a', 'a'), cardB, item('card-c', 'c')])

    const fromA = chainSuggestionsFor(a, idx)
    const fromC = chainSuggestionsFor(c, idx)

    expect(fromA[0]!.item).toBe(cardB)
    expect(fromC[0]!.item).toBe(cardB) // the SAME card object, not a second one
    expect(fromA[0]!.item.id).toBe(fromC[0]!.item.id)
    // …each carrying its OWN edge's reason.
    expect(fromA[0]!.ref.rationale).toBe('reached from a')
    expect(fromC[0]!.ref.rationale).toBe('reached from c')
  })

  it('is one hop deep — never the chain beyond the target', () => {
    // a → b → c. a suggests b alone; what b suggests is b's card's business.
    const a = tc('a', [ref('b')])
    const idx = indexItemsByTestCase([item('card-a', 'a'), item('card-b', 'b'), item('card-c', 'c')])
    expect(chainSuggestionsFor(a, idx).map((s) => s.item.id)).toEqual(['card-b'])
  })

  it('terminates on a cycle in the graph — two cards may suggest each other', () => {
    // a ↔ b is a legitimate graph, not a defect: with no materialisation there is
    // nothing to recurse into, so no cycle guard is needed. Each simply lists the
    // other, once.
    const a = tc('a', [ref('b')])
    const b = tc('b', [ref('a')])
    const idx = indexItemsByTestCase([item('card-a', 'a'), item('card-b', 'b')])
    expect(chainSuggestionsFor(a, idx).map((s) => s.item.id)).toEqual(['card-b'])
    expect(chainSuggestionsFor(b, idx).map((s) => s.item.id)).toEqual(['card-a'])
  })

  it('suggests a self-edge’s own card without inventing a second one', () => {
    const a = tc('a', [ref('a')])
    const cardA = item('card-a', 'a')
    const idx = indexItemsByTestCase([cardA])
    expect(chainSuggestionsFor(a, idx).map((s) => s.item)).toEqual([cardA])
  })

  it('skips a target with no card in this engagement — nothing to navigate to', () => {
    const source = tc('a', [ref('b'), ref('missing')])
    const idx = indexItemsByTestCase([item('card-a', 'a'), item('card-b', 'b')])
    expect(chainSuggestionsFor(source, idx).map((s) => s.item.id)).toEqual(['card-b'])
  })

  it('returns nothing for a test case that chains nowhere, or is not loaded', () => {
    const idx = indexItemsByTestCase([item('card-a', 'a')])
    expect(chainSuggestionsFor(tc('a'), idx)).toEqual([])
    expect(chainSuggestionsFor(undefined, idx)).toEqual([])
  })
})
