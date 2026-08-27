import type { CoverageItem, TestCase } from '../api/types'

interface CategoryGroup {
  category: string
  categoryOrder: number
  items: { item: CoverageItem; testCase: TestCase | undefined }[]
}

// Items whose test case is not yet loaded sort last, deterministically.
const LAST = Number.MAX_SAFE_INTEGER

/**
 * Group coverage items by category and sort by the methodology's *explicit*
 * ordering: categories by `category_order`, test cases within a category by
 * `order_index`. Never relies on insertion order or id sorting — alphabetical
 * fallbacks are tiebreakers only, used when explicit order is unavailable.
 */
export function groupByCategory(
  items: CoverageItem[],
  testCases: Map<string, TestCase> | undefined,
): CategoryGroup[] {
  const groups = new Map<string, CategoryGroup>()
  for (const item of items) {
    const testCase = testCases?.get(item.test_case_id)
    const category = testCase?.category ?? 'Other'
    const categoryOrder = testCase?.category_order ?? LAST
    const group = groups.get(category)
    if (!group) {
      groups.set(category, { category, categoryOrder, items: [{ item, testCase }] })
    } else {
      group.categoryOrder = Math.min(group.categoryOrder, categoryOrder)
      group.items.push({ item, testCase })
    }
  }

  const sorted = [...groups.values()].sort(
    (a, b) => a.categoryOrder - b.categoryOrder || a.category.localeCompare(b.category),
  )
  for (const group of sorted) {
    group.items.sort(
      (a, b) =>
        (a.testCase?.order_index ?? LAST) - (b.testCase?.order_index ?? LAST) ||
        (a.testCase?.external_id ?? '').localeCompare(b.testCase?.external_id ?? ''),
    )
  }
  return sorted
}
