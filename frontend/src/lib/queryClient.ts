import { QueryClient } from '@tanstack/react-query'
import { ApiError } from '../api/client'

// Do not retry on client-side / auth errors — retrying a 401 or 404 is pointless.
const NON_RETRYABLE = new Set([400, 401, 403, 404, 409, 422, 429])

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: (failureCount, error) => {
          if (error instanceof ApiError && NON_RETRYABLE.has(error.status)) return false
          return failureCount < 2
        },
        staleTime: 5_000,
        refetchOnWindowFocus: false,
      },
      mutations: { retry: false },
    },
  })
}

export const queryKeys = {
  me: ['me'] as const,
  instance: ['instance'] as const,
  settings: ['settings'] as const,
  audit: (filters: Record<string, string | undefined>) => ['audit', filters] as const,
  notesPolicy: ['notes-policy'] as const,
  users: ['users'] as const,
  engagements: ['engagements'] as const,
  engagement: (id: string) => ['engagement', id] as const,
  members: (id: string) => ['members', id] as const,
  memberSearch: (id: string, q: string) => ['member-search', id, q] as const,
  coverage: (id: string) => ['coverage', id] as const,
  summary: (id: string) => ['summary', id] as const,
  testCases: ['test-cases'] as const,
  methodologies: ['methodologies'] as const,
  methodologiesUsage: ['methodologies', 'usage'] as const,
}
