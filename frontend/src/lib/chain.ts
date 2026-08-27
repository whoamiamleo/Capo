// Chain suggestions.
//
// A test case is exactly ONE card per engagement, always, carrying the single
// state the crew works on. Chains create nothing: a Pwned finding merely points
// at the test cases it chains to, and each of those is that test case's same one
// card. So a target chained to from several sources appears in several suggestion
// lists but is never a second card and never a second state.
//
// That makes this derivation trivial — the chain graph already lives on the test
// case (`chained_test_cases`, per-edge rationale included), so a suggestion is
// just that edge resolved to the target's card. No occurrences, no parent_id
// spine, no provenance, and no cycle guard: a suggestion list is one hop deep, so
// a cycle in the graph simply means two cards suggest each other, which is finite
// and true. Depth is walked by the tester, one "Go to" at a time.

import type { CoverageItem, TestCase, TestCaseRef } from '../api/types'

export interface ChainSuggestion {
  /** The target's single card — what "Go to" navigates to. */
  item: CoverageItem
  /** The target test case, carrying this edge's authored rationale. */
  ref: TestCaseRef
}

/** test_case_id -> that test case's one coverage item in this engagement. */
export function indexItemsByTestCase(items: CoverageItem[]): Map<string, CoverageItem> {
  return new Map(items.map((i) => [i.test_case_id, i]))
}

/**
 * The cards a Pwned finding suggests looking at next — its test case's outgoing
 * chain edges, each resolved to the target's single card, in authored order.
 *
 * A target with no card in this engagement is skipped: there is nothing to
 * navigate to. Seed-time integrity validation keeps edges within a methodology,
 * so this only happens if that methodology was never bootstrapped here.
 */
export function chainSuggestionsFor(
  testCase: TestCase | undefined,
  itemByTestCase: Map<string, CoverageItem>,
): ChainSuggestion[] {
  if (!testCase) return []
  const out: ChainSuggestion[] = []
  for (const ref of testCase.chained_test_cases) {
    const item = itemByTestCase.get(ref.id)
    if (item) out.push({ item, ref })
  }
  return out
}
