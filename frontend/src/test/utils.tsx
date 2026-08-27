import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement, ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'

function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  })
}

export function renderWithProviders(ui: ReactElement, { route = '/' } = {}) {
  const client = testQueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>
        {children}
      </MemoryRouter>
    </QueryClientProvider>
  )
  return { client, ...render(ui, { wrapper }) }
}

/** Wrapper + client for renderHook (no router). */
export function hookWrapper() {
  const client = testQueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

// --- Fixtures --------------------------------------------------------------
// Entity IDs are server-generated UUIDs in the real model, so the mock data uses
// UUID-shaped values too (guarded by idShape.test.ts). `external_id` (WSTG-…) is
// a domain identifier, not an entity id, so it is not a UUID.
export const ids = {
  user: '11111111-1111-4111-8111-111111111111',
  engagement: '22222222-2222-4222-8222-222222222222',
  engagementAlt: '2a2a2a2a-2222-4222-8222-222222222222',
  engagementNew: '23232323-2323-4323-8323-232323232323',
  methodology: '33333333-3333-4333-8333-333333333333',
  testCaseIdor: '44444444-4444-4444-8444-444444444444',
  testCasePriv: '55555555-5555-4555-8555-555555555555',
  itemIdor: '66666666-6666-4666-8666-666666666666',
  itemPriv: '77777777-7777-4777-8777-777777777777',
} as const

export const fixtures = {
  user: {
    id: ids.user,
    name: 'Alice',
    role: 'lead' as const,
    is_verified: true,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  engagement: {
    id: ids.engagement,
    client_name: 'AcmeCorp',
    engagement_type: 'web_app' as const,
    scope: [],
    start_date: null,
    end_date: null,
    status: 'active' as const,
    time_budget: null,
    coverage_goal: null,
    app_complexity: null,
    created_by: ids.user,
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  testCase: {
    id: ids.testCaseIdor,
    external_id: 'WSTG-ATHZ-04',
    methodology_id: ids.methodology,
    category: 'Authorization',
    category_order: 5,
    order_index: 4,
    name: 'Testing for Insecure Direct Object References',
    description: 'IDOR',
    reference_url:
      'https://owasp.org/www-project-web-security-testing-guide/v42/4-Web_Application_Security_Testing/05-Authorization_Testing/04-Testing_for_Insecure_Direct_Object_References',
    base_priority: 'high' as const,
    compliance_mappings: {},
    chained_test_cases: [],
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  coverageItem: {
    id: ids.itemIdor,
    engagement_id: ids.engagement,
    test_case_id: ids.testCaseIdor,
    assigned_to: null,
    status: 'not_started' as const,
    notes: null,
    adjusted_priority: null,
    chaining_flag: false,
    linked_coverage_items: [],
    timestamp: '2026-01-01T00:00:00Z',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  summary: {
    engagement_id: ids.engagement,
    total: 2,
    by_status: {
      not_started: 1,
      in_progress: 0,
      completed: 1,
      blocked: 0,
      not_applicable: 0,
    },
    completion_percent: 50,
  },
  // The two nodes of a chain.unlocked event, exactly as the API sends them
  // (schemas.chaining.ChainNode): the finding that was Pwned, and one it suggests.
  chainSource: {
    coverage_item_id: ids.itemIdor,
    test_case_id: ids.testCaseIdor,
    external_id: 'WSTG-ATHZ-04',
    name: 'Insecure Direct Object References',
  },
  suggestion: {
    coverage_item_id: ids.itemPriv,
    test_case_id: ids.testCasePriv,
    external_id: 'WSTG-ATHZ-03',
    name: 'Testing for Privilege Escalation',
  },
  methodology: { id: ids.methodology, name: 'OWASP WSTG', version: '4.2', description: null },
}
