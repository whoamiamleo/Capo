import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  audit,
  catalogue,
  coverage,
  engagements,
  instance,
  instanceSettings,
  members,
  notesPolicy,
  usersAdmin,
} from '../api/endpoints'
import type { AuditQuery } from '../api/endpoints'
import type { CoverageItemPatch } from '../api/endpoints'
import type {
  CoverageItem,
  EngagementStatus,
  InstanceSettingsUpdate,
  TestCase,
  UserRole,
} from '../api/types'
import { queryKeys } from '../lib/queryClient'

export function useInstanceConfig() {
  return useQuery({
    queryKey: queryKeys.instance,
    queryFn: instance.get,
    staleTime: 5 * 60_000,
  })
}

// --- Instance settings (root-only) -----------------------------------------
export function useInstanceSettings() {
  return useQuery({ queryKey: queryKeys.settings, queryFn: instanceSettings.get })
}

export function useUpdateInstanceSettings() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (input: InstanceSettingsUpdate) => instanceSettings.update(input),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.settings })
      // Enforcement reads the notes-policy enabled flag — refresh it so the board
      // gate appears/disappears immediately after a toggle.
      qc.invalidateQueries({ queryKey: queryKeys.notesPolicy })
    },
  })
}

export function useUpdateCompany() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (company: string) => instanceSettings.updateCompany(company),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.settings })
      // The company shows in the app header (GET /instance) — refresh it so the
      // rename takes effect live everywhere, no reload.
      qc.invalidateQueries({ queryKey: queryKeys.instance })
    },
  })
}

export function useAddRegistrationDomain() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (domain: string) => instanceSettings.addDomain(domain),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.settings }),
  })
}

export function useRemoveRegistrationDomain() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (domain: string) => instanceSettings.removeDomain(domain),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.settings }),
  })
}

export function useAddRegistrationEmail() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (email: string) => instanceSettings.addEmail(email),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.settings }),
  })
}

export function useRemoveRegistrationEmail() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (email: string) => instanceSettings.removeEmail(email),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.settings }),
  })
}

// --- Admin Users screen ----------------------------------------------------
export function useAllUsers() {
  return useQuery({ queryKey: queryKeys.users, queryFn: usersAdmin.list })
}

export function useSetUserRole() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: UserRole }) =>
      usersAdmin.setRole(userId, role),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.users }),
  })
}

// --- Security audit log (root-only, read-only) -----------------------------
export const AUDIT_PAGE_SIZE = 200

/** The audit log, newest first, one page at a time ("Load older records"). */
export function useAuditLog(filters: AuditQuery) {
  return useInfiniteQuery({
    queryKey: queryKeys.audit(filters as Record<string, string | undefined>),
    queryFn: ({ pageParam }) =>
      audit.list({ ...filters, skip: String(pageParam), limit: String(AUDIT_PAGE_SIZE) }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) =>
      last.length < AUDIT_PAGE_SIZE ? undefined : pages.length * AUDIT_PAGE_SIZE,
  })
}

export function useDeleteUser() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) => usersAdmin.remove(userId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.users }),
  })
}

// --- Notes policy ----------------------------------------------------------
export function useNotesPolicy() {
  return useQuery({ queryKey: queryKeys.notesPolicy, queryFn: notesPolicy.get })
}

export function useAcknowledgeNotesPolicy() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => notesPolicy.acknowledge(),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.notesPolicy }),
  })
}

export function useEngagements() {
  return useQuery({ queryKey: queryKeys.engagements, queryFn: engagements.list })
}

export function useCreateEngagement() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: engagements.create,
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.engagements }),
  })
}

export function useEngagement(id: string) {
  return useQuery({
    queryKey: queryKeys.engagement(id),
    queryFn: () => engagements.get(id),
  })
}

export function useUpdateEngagementStatus(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (status: EngagementStatus) =>
      engagements.update(engagementId, { status }),
    onSuccess: () => {
      // The detail view reads this engagement; the list card renders its badge.
      qc.invalidateQueries({ queryKey: queryKeys.engagement(engagementId) })
      qc.invalidateQueries({ queryKey: queryKeys.engagements })
    },
  })
}

export function useDeleteEngagement() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => engagements.remove(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.engagements }),
  })
}

export function useTransferOwner(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (newOwnerId: string) => engagements.transferOwner(engagementId, newOwnerId),
    onSuccess: () => {
      // Ownership (created_by) and the member roster (roles + manager rights)
      // both change, so refresh both views.
      qc.invalidateQueries({ queryKey: queryKeys.engagement(engagementId) })
      qc.invalidateQueries({ queryKey: queryKeys.members(engagementId) })
    },
  })
}

export function useCoverageItems(engagementId: string) {
  return useQuery({
    queryKey: queryKeys.coverage(engagementId),
    queryFn: () => coverage.list(engagementId),
  })
}

export function useCoverageSummary(engagementId: string) {
  return useQuery({
    queryKey: queryKeys.summary(engagementId),
    queryFn: () => engagements.summary(engagementId),
  })
}

/** Test case catalogue indexed by id, for enriching coverage items. */
export function useTestCaseMap() {
  return useQuery({
    queryKey: queryKeys.testCases,
    queryFn: catalogue.testCases,
    staleTime: 5 * 60_000,
    select: (list: TestCase[]) => new Map(list.map((tc) => [tc.id, tc])),
  })
}

export function useMethodologies() {
  return useQuery({
    queryKey: queryKeys.methodologies,
    queryFn: catalogue.methodologies,
    staleTime: 5 * 60_000,
  })
}

// Root-only methodology import. Invalidates the catalogue so a new/updated
// methodology appears in the bootstrap dropdown immediately.
export function useImportMethodology() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ file, confirm }: { file: File; confirm?: boolean }) =>
      catalogue.importMethodology(file, confirm ?? false),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.methodologies })
      qc.invalidateQueries({ queryKey: queryKeys.methodologiesUsage })
      qc.invalidateQueries({ queryKey: queryKeys.testCases })
    },
  })
}

// Root/admin: methodologies with test-case + engagement-usage counts.
export function useMethodologiesUsage() {
  return useQuery({
    queryKey: queryKeys.methodologiesUsage,
    queryFn: catalogue.usage,
  })
}

// Root/admin: delete a methodology (server blocks if in use → 409).
export function useDeleteMethodology() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => catalogue.deleteMethodology(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.methodologiesUsage })
      qc.invalidateQueries({ queryKey: queryKeys.methodologies })
    },
  })
}

export function useUpdateCoverageItem(engagementId: string) {
  const qc = useQueryClient()
  const key = queryKeys.coverage(engagementId)
  // Per-id in-flight set — NOT the single shared mutation.variables — so one
  // row's toggle can't prematurely re-enable or disable another during rapid
  // multi-row interaction.
  const [pendingIds, setPendingIds] = useState<Set<string>>(new Set())
  const mutation = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: CoverageItemPatch }) =>
      coverage.update(id, patch),
    // Optimistic: patch the item in the cache immediately so the controlled Pwned
    // checkbox (and status/assignee) reflects intent instantly. This closes the
    // stale-but-enabled window that let a rapid second click send a duplicate or
    // opposite write. Mirrors useDeleteCoverageItem's optimistic pattern.
    onMutate: async ({ id, patch }) => {
      await qc.cancelQueries({ queryKey: key })
      const previous = qc.getQueryData<CoverageItem[]>(key)
      if (previous) {
        qc.setQueryData<CoverageItem[]>(
          key,
          previous.map((it) => (it.id === id ? { ...it, ...patch } : it)),
        )
      }
      setPendingIds((s) => new Set(s).add(id))
      return { previous }
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.previous) qc.setQueryData(key, ctx.previous)
    },
    // Reconcile with server truth (materialised/pruned children, timestamps).
    onSettled: (_data, _err, { id }) => {
      setPendingIds((s) => {
        const next = new Set(s)
        next.delete(id)
        return next
      })
      qc.invalidateQueries({ queryKey: key })
      qc.invalidateQueries({ queryKey: queryKeys.summary(engagementId) })
    },
  })
  return Object.assign(mutation, { pendingIds })
}

// --- Members ---------------------------------------------------------------
export function useMembers(engagementId: string) {
  return useQuery({
    queryKey: queryKeys.members(engagementId),
    queryFn: () => members.list(engagementId),
  })
}

// The API refuses shorter queries, so the directory cannot be walked a letter
// at a time. Mirrored here only to avoid sending requests it would refuse.
export const MEMBER_SEARCH_MIN_CHARS = 3

export function useMemberSearch(engagementId: string, q: string, enabled: boolean) {
  return useQuery({
    queryKey: queryKeys.memberSearch(engagementId, q),
    queryFn: () => members.search(engagementId, q.trim()),
    enabled: enabled && q.trim().length >= MEMBER_SEARCH_MIN_CHARS,
  })
}

export function useAddMember(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) => members.add(engagementId, userId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.members(engagementId) }),
  })
}

export function useRemoveMember(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) => members.remove(engagementId, userId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.members(engagementId) }),
  })
}

export function useSetManager(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ userId, grant }: { userId: string; grant: boolean }) =>
      grant
        ? members.grantManager(engagementId, userId)
        : members.revokeManager(engagementId, userId),
    onSuccess: () => qc.invalidateQueries({ queryKey: queryKeys.members(engagementId) }),
  })
}

export function useBootstrap(engagementId: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (methodologyId: string) =>
      engagements.bootstrap(engagementId, methodologyId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.coverage(engagementId) })
      qc.invalidateQueries({ queryKey: queryKeys.summary(engagementId) })
    },
  })
}
