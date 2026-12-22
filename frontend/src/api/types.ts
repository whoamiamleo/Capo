// Types mirroring the backend API boundary (FastAPI/Pydantic schemas).

export type UserRole = 'root' | 'admin' | 'lead' | 'consultant'

export type EngagementType =
  | 'web_app'
  | 'mobile_app'
  | 'api'
  | 'external_network'
  | 'internal_network'
  | 'cloud'
  | 'wireless'
  | 'thick_client'
  | 'social_engineering'
  | 'physical'
  | 'red_team'

export type EngagementStatus =
  | 'planning'
  | 'active'
  | 'on_hold'
  | 'completed'
  | 'cancelled'

export type CoverageStatus =
  | 'not_started'
  | 'in_progress'
  | 'completed'
  | 'blocked'
  | 'not_applicable'

export type Priority = 'info' | 'low' | 'medium' | 'high' | 'critical'

export interface User {
  id: string
  name: string
  role: UserRole
  is_verified: boolean
  created_at: string
  updated_at: string
}

export interface InstanceConfig {
  // Instance-wide company name; null until set via the host CLI.
  company: string | null
}

export interface MethodologyUsage {
  id: string
  name: string
  version: string
  test_case_count: number
  engagements_using: number
}

export interface MethodologyImportResult {
  status: 'created' | 'updated'
  name: string
  version: string
  cases: number
  inserted: number
  updated: number
  chains: number
  retained: number
  in_use_engagements: number
}

// The 409 body when a re-import would alter a live (already-bootstrapped)
// methodology; the UI must confirm before clobbering it.
export interface MethodologyImportConflict {
  requires_confirmation: true
  name: string
  version: string
  in_use_engagements: number
  message: string
}

export interface AuditEntry {
  id: string
  event_type: string
  actor_user_id: string | null
  actor_email: string | null
  actor_name: string | null
  target_user_id: string | null
  target_email: string | null
  target_name: string | null
  outcome: string | null
  source_ip: string | null
  detail: Record<string, unknown> | null
  created_at: string
}

export interface InstanceSettings {
  // Root-managed instance settings.
  notes_policy_enabled: boolean
  // Exact registration email-domain allowlist (may be empty = closed).
  allowed_registration_domains: string[]
  // Exact explicit-email allowlist (may be empty). An email may register if its
  // domain is allowed OR its exact address is one of these.
  allowed_registration_emails: string[]
  // Instance-wide company name; null until set (host CLI or root Settings).
  company: string | null
}

// The full-replace PUT /settings body: company is managed by its own endpoint
// (PUT /settings/company), so it is not part of this payload.
// A partial edit: a field left out is left unchanged on the server.
export type InstanceSettingsUpdate = Partial<Omit<InstanceSettings, 'company'>>

export interface NotesPolicy {
  version: string
  text: string
  reminder: string
  enabled: boolean
  acknowledged: boolean
}

export interface MemberDetail {
  user_id: string
  name: string
  email: string | null
  role: 'lead' | 'member'
  user_role: UserRole
  is_manager: boolean
}

export interface UserSearchResult {
  // id rides along for the add call; the UI displays only name + email.
  id: string
  name: string
  email: string | null
}

export interface UserAdminView {
  // id rides along for the role-change call; the UI displays only name/email/role.
  id: string
  name: string
  email: string | null
  role: UserRole
}

export interface Engagement {
  id: string
  client_name: string
  engagement_type: EngagementType
  scope: string[]
  start_date: string | null
  end_date: string | null
  status: EngagementStatus
  time_budget: number | null
  coverage_goal: number | null
  app_complexity: 'low' | 'medium' | 'high' | null
  // The engagement owner (creator); protected from removal/manager-revoke.
  created_by: string | null
  created_at: string
  updated_at: string
}

export interface CoverageItem {
  id: string
  engagement_id: string
  test_case_id: string
  assigned_to: string | null
  status: CoverageStatus
  notes: string | null
  adjusted_priority: Priority | null
  chaining_flag: boolean
  linked_coverage_items: { id: string; test_case_id: string; status: CoverageStatus }[]
  timestamp: string
  created_at: string
  updated_at: string
}

/** Fields identifying a test case, whether standalone or embedded as a target.
 *  Local to this module and deliberately NOT exported: unlike everything else
 *  here it mirrors no backend schema — it exists only so TestCaseRef and TestCase
 *  can share their common half without one extending the other. */
interface TestCaseIdentity {
  id: string
  external_id: string | null
  category: string
  name: string
  base_priority: Priority
}

/** A chain target as embedded in its source's `chained_test_cases` — i.e. one
 *  EDGE. `rationale` lives here and not on TestCase because it describes the
 *  edge: the same case reached from another source has a different rationale. */
export interface TestCaseRef extends TestCaseIdentity {
  /** WHY this edge exists, authored in the methodology file. Null for chains
   *  wired ad hoc through the API, which carry no authored reasoning. */
  rationale: string | null
}

export interface TestCase extends TestCaseIdentity {
  methodology_id: string
  // Explicit methodological ordering (categories, then within-category sequence).
  category_order: number
  order_index: number
  description: string | null
  // Exact per-case OWASP WSTG page URL.
  reference_url: string | null
  compliance_mappings: Record<string, string[]>
  chained_test_cases: TestCaseRef[]
  created_at: string
  updated_at: string
}

export interface Methodology {
  id: string
  name: string
  version: string
  description: string | null
}

export interface CoverageSummary {
  engagement_id: string
  total: number
  by_status: Record<CoverageStatus, number>
  completion_percent: number
}

export interface ChainNode {
  coverage_item_id: string
  test_case_id: string
  external_id: string | null
  name: string
}

// --- WebSocket events ------------------------------------------------------
export interface ChainUnlockedData {
  source: ChainNode
  suggestions: ChainNode[]
}

export type CoverageEvent =
  | { event: 'connected'; engagement_id: string; data: { subscribers: number } }
  | { event: 'coverage_item.created'; engagement_id: string; data: CoverageItem }
  | { event: 'coverage_item.updated'; engagement_id: string; data: CoverageItem }
  | { event: 'coverage_item.deleted'; engagement_id: string; data: { id: string } }
  | {
      event: 'coverage.bootstrapped'
      engagement_id: string
      data: { created: number; methodology_id: string }
    }
  | { event: 'chain.unlocked'; engagement_id: string; data: ChainUnlockedData }
