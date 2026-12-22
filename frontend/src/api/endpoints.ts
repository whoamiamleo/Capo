// Typed endpoint functions grouped by resource.
import { api } from './client'
import type {
  AuditEntry,
  CoverageItem,
  CoverageStatus,
  CoverageSummary,
  Engagement,
  EngagementStatus,
  EngagementType,
  InstanceConfig,
  InstanceSettings,
  InstanceSettingsUpdate,
  MemberDetail,
  MethodologyImportResult,
  MethodologyUsage,
  NotesPolicy,
  Methodology,
  TestCase,
  User,
  UserAdminView,
  UserRole,
  UserSearchResult,
} from './types'

// The server caps one page at this many rows (MAX_PAGE_LIMIT).
const PAGE_SIZE = 500

/**
 * Read every page of a list endpoint. Lists the UI treats as complete (the
 * board, the catalogue) must not stop at one page, or a large engagement or
 * catalogue silently loses rows. A row that shifts pages mid-read (it was
 * updated) is kept once.
 */
async function getAll<T extends { id: string }>(path: string): Promise<T[]> {
  const sep = path.includes('?') ? '&' : '?'
  const seen = new Set<string>()
  const out: T[] = []
  for (let skip = 0; ; skip += PAGE_SIZE) {
    const page = await api.get<T[]>(`${path}${sep}skip=${skip}&limit=${PAGE_SIZE}`)
    for (const row of page) {
      if (!seen.has(row.id)) {
        seen.add(row.id)
        out.push(row)
      }
    }
    if (page.length < PAGE_SIZE) return out
  }
}

// --- Auth ------------------------------------------------------------------
export const auth = {
  me: () => api.get<User>('/auth/me'),
  login: (email: string, password: string) =>
    api.post<User>('/auth/login', { email, password }),
  // Returns a GENERIC body naming no account: the response is identical whether
  // the address was free or already registered, so there is nothing here to read.
  register: (input: { name: string; email: string; password: string }) =>
    api.post<{ detail: string }>('/auth/register', input),
  verifyEmail: (token: string, password: string) =>
    api.post<{ detail: string }>('/auth/verify-email', { token, password }),
  resendVerification: (email: string) =>
    api.post<{ detail: string }>('/auth/resend-verification', { email }),
  // Logged-out recovery. The request response is deliberately identical whether or
  // not the address has an account, so the UI must not read anything into it.
  requestPasswordReset: (email: string) =>
    api.post<{ detail: string }>('/auth/password-reset/request', { email }),
  confirmPasswordReset: (input: { token: string; new_password: string }) =>
    api.post<{ detail: string }>('/auth/password-reset/confirm', input),
  // Signed-in change. Requires the current password, so a stolen session alone
  // cannot lock the owner out.
  changePassword: (input: { current_password: string; new_password: string }) =>
    api.post<{ detail: string }>('/auth/change-password', input),
  logout: () => api.post<{ detail: string }>('/auth/logout'),
}

// --- Instance config -------------------------------------------------------
export const instance = {
  get: () => api.get<InstanceConfig>('/instance'),
}

// --- Security audit log (root-only, read-only) -----------------------------
export interface AuditQuery {
  event_type?: string
  actor_user_id?: string
  start?: string
  end?: string
}
export const audit = {
  list: (q: AuditQuery = {}) => {
    const params = new URLSearchParams()
    for (const [k, v] of Object.entries(q)) if (v) params.set(k, v)
    const qs = params.toString()
    return api.get<AuditEntry[]>(`/audit${qs ? `?${qs}` : ''}`)
  },
}

// --- Instance settings (root-only) -----------------------------------------
export const instanceSettings = {
  get: () => api.get<InstanceSettings>('/settings'),
  update: (input: InstanceSettingsUpdate) => api.put<InstanceSettings>('/settings', input),
  updateCompany: (company: string) =>
    api.put<InstanceSettings>('/settings/company', { company }),
  addDomain: (domain: string) =>
    api.post<InstanceSettings>('/settings/registration-domains', { domain }),
  removeDomain: (domain: string) =>
    api.del<InstanceSettings>(`/settings/registration-domains/${encodeURIComponent(domain)}`),
  addEmail: (email: string) =>
    api.post<InstanceSettings>('/settings/registration-emails', { email }),
  removeEmail: (email: string) =>
    // A query parameter: an address may hold a "/", which a path segment cannot.
    api.del<InstanceSettings>(
      `/settings/registration-emails?${new URLSearchParams({ email }).toString()}`,
    ),
}

// --- Notes policy ----------------------------------------------------------
export const notesPolicy = {
  get: () => api.get<NotesPolicy>('/notes-policy'),
  acknowledge: () => api.post<unknown>('/notes-policy/acknowledge'),
}

// --- Users (admin Users screen) --------------------------------------------
export const usersAdmin = {
  list: () => api.get<UserAdminView[]>('/users'),
  setRole: (id: string, role: UserRole) =>
    api.patch<User>(`/users/${id}/role`, { role }),
  remove: (id: string) => api.del<void>(`/users/${id}`),
}

// --- Engagements -----------------------------------------------------------
export const engagements = {
  list: () => getAll<Engagement>('/engagements'),
  get: (id: string) => api.get<Engagement>(`/engagements/${id}`),
  create: (input: {
    client_name: string
    engagement_type: EngagementType
    scope?: string[]
  }) => api.post<Engagement>('/engagements', input),
  update: (id: string, patch: { status?: EngagementStatus }) =>
    api.patch<Engagement>(`/engagements/${id}`, patch),
  summary: (id: string) =>
    api.get<CoverageSummary>(`/engagements/${id}/coverage-summary`),
  remove: (id: string) => api.del<void>(`/engagements/${id}`),
  transferOwner: (id: string, newOwnerId: string) =>
    api.post<Engagement>(`/engagements/${id}/transfer`, { new_owner_id: newOwnerId }),
  bootstrap: (id: string, methodologyId: string) =>
    api.post<CoverageItem[]>(
      `/engagements/${id}/coverage/bootstrap?methodology_id=${methodologyId}`,
    ),
}

// --- Engagement members ----------------------------------------------------
export const members = {
  list: (engagementId: string) =>
    api.get<MemberDetail[]>(`/engagements/${engagementId}/members`),
  search: (engagementId: string, q: string) =>
    api.get<UserSearchResult[]>(
      `/engagements/${engagementId}/member-search?q=${encodeURIComponent(q)}`,
    ),
  add: (engagementId: string, userId: string) =>
    api.post<unknown>(`/engagements/${engagementId}/members`, { user_id: userId }),
  remove: (engagementId: string, userId: string) =>
    api.del<void>(`/engagements/${engagementId}/members/${userId}`),
  grantManager: (engagementId: string, userId: string) =>
    api.put<unknown>(`/engagements/${engagementId}/members/${userId}/manager`),
  revokeManager: (engagementId: string, userId: string) =>
    api.del<void>(`/engagements/${engagementId}/members/${userId}/manager`),
}

// --- Coverage items --------------------------------------------------------
export interface CoverageItemPatch {
  status?: CoverageStatus
  assigned_to?: string | null
  notes?: string | null
  chaining_flag?: boolean
}

export const coverage = {
  list: (engagementId: string) =>
    getAll<CoverageItem>(`/coverage-items?engagement_id=${engagementId}`),
  update: (id: string, patch: CoverageItemPatch) =>
    api.patch<CoverageItem>(`/coverage-items/${id}`, patch),
  remove: (id: string) => api.del<void>(`/coverage-items/${id}`),
}

// --- Catalogue (shared) ----------------------------------------------------
export const catalogue = {
  methodologies: () => getAll<Methodology>('/methodologies'),
  testCases: () => getAll<TestCase>('/test-cases'),
  // Root-only methodology import (multipart file upload). `confirm` proceeds past
  // the in-use-conflict guard (409).
  importMethodology: (file: File, confirm = false) => {
    const form = new FormData()
    form.append('file', file)
    form.append('confirm', String(confirm))
    return api.upload<MethodologyImportResult>('/methodologies/import', form)
  },
  // Root/admin: methodologies with test-case + engagement-usage counts (mgmt view).
  usage: () => api.get<MethodologyUsage[]>('/methodologies/usage'),
  deleteMethodology: (id: string) => api.del<void>(`/methodologies/${id}`),
}
