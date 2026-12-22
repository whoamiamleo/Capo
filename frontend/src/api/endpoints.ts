// Typed endpoint functions grouped by resource.
import { api, ApiError } from './client'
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

/**
 * Build an API path, encoding every interpolated value as one path segment (or
 * query value), so an id taken from the address bar can never add segments,
 * walk up with "..", or start a query string of its own.
 */
export function p(strings: TemplateStringsArray, ...values: (string | number)[]): string {
  return strings.reduce(
    (out, s, i) => out + s + (i < values.length ? encodeURIComponent(String(values[i])) : ''),
    '',
  )
}

// The default server cap on one page (MAX_PAGE_LIMIT). An operator may set it
// lower, which the server answers with a 422, so the page size halves until a
// page is accepted.
const PAGE_SIZE = 500

/**
 * Read every page of a list endpoint. Lists the UI treats as complete (the
 * board, the catalogue) must not stop at one page, or a large engagement or
 * catalogue silently loses rows. A row that shifts pages mid-read (it was
 * updated) is kept once, and a full page that brings no new row ends the read,
 * so a misbehaving server cannot keep it looping.
 */
async function getAll<T extends { id: string }>(path: string): Promise<T[]> {
  const sep = path.includes('?') ? '&' : '?'
  const seen = new Set<string>()
  const out: T[] = []
  let limit = PAGE_SIZE
  for (let skip = 0; ; ) {
    let page: T[]
    try {
      page = await api.get<T[]>(`${path}${sep}skip=${skip}&limit=${limit}`)
    } catch (err) {
      if (err instanceof ApiError && err.status === 422 && limit > 1) {
        limit = Math.floor(limit / 2)
        continue
      }
      throw err
    }
    let fresh = 0
    for (const row of page) {
      if (!seen.has(row.id)) {
        seen.add(row.id)
        out.push(row)
        fresh += 1
      }
    }
    if (page.length < limit || fresh === 0) return out
    skip += page.length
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
  skip?: string
  limit?: string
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
    api.del<InstanceSettings>(p`/settings/registration-domains/${domain}`),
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
    api.patch<User>(p`/users/${id}/role`, { role }),
  remove: (id: string) => api.del<void>(p`/users/${id}`),
}

// --- Engagements -----------------------------------------------------------
export const engagements = {
  list: () => getAll<Engagement>('/engagements'),
  get: (id: string) => api.get<Engagement>(p`/engagements/${id}`),
  create: (input: {
    client_name: string
    engagement_type: EngagementType
    scope?: string[]
  }) => api.post<Engagement>('/engagements', input),
  update: (id: string, patch: { status?: EngagementStatus }) =>
    api.patch<Engagement>(p`/engagements/${id}`, patch),
  summary: (id: string) =>
    api.get<CoverageSummary>(p`/engagements/${id}/coverage-summary`),
  remove: (id: string) => api.del<void>(p`/engagements/${id}`),
  transferOwner: (id: string, newOwnerId: string) =>
    api.post<Engagement>(p`/engagements/${id}/transfer`, { new_owner_id: newOwnerId }),
  bootstrap: (id: string, methodologyId: string) =>
    api.post<CoverageItem[]>(
      p`/engagements/${id}/coverage/bootstrap?methodology_id=${methodologyId}`,
    ),
}

// --- Engagement members ----------------------------------------------------
export const members = {
  list: (engagementId: string) =>
    api.get<MemberDetail[]>(p`/engagements/${engagementId}/members`),
  search: (engagementId: string, q: string) =>
    api.get<UserSearchResult[]>(
      p`/engagements/${engagementId}/member-search?q=${q}`,
    ),
  add: (engagementId: string, userId: string) =>
    api.post<unknown>(p`/engagements/${engagementId}/members`, { user_id: userId }),
  remove: (engagementId: string, userId: string) =>
    api.del<void>(p`/engagements/${engagementId}/members/${userId}`),
  grantManager: (engagementId: string, userId: string) =>
    api.put<unknown>(p`/engagements/${engagementId}/members/${userId}/manager`),
  revokeManager: (engagementId: string, userId: string) =>
    api.del<void>(p`/engagements/${engagementId}/members/${userId}/manager`),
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
    getAll<CoverageItem>(p`/coverage-items?engagement_id=${engagementId}`),
  update: (id: string, patch: CoverageItemPatch) =>
    api.patch<CoverageItem>(p`/coverage-items/${id}`, patch),
  remove: (id: string) => api.del<void>(p`/coverage-items/${id}`),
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
  deleteMethodology: (id: string) => api.del<void>(p`/methodologies/${id}`),
}
