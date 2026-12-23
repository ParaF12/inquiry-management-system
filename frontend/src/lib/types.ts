// ---- Auth / Users ---------------------------------------------------------
export interface Role {
  id: string
  code: string
  name: string
}

export interface User {
  id: string
  email: string
  full_name: string
  is_active: boolean
  is_staff?: boolean
  is_mfa_enabled: boolean
  roles: string[] | Role[]
  date_joined?: string
  last_login?: string | null
}

export interface LoginResponse {
  access: string
  refresh: string
  user: User
}

export interface Paginated<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

// ---- Tenancy ---------------------------------------------------------------
export interface Tenant {
  id: string
  name: string
  slug: string
  status: string
  plan: string
  timezone: string
  settings: Record<string, unknown>
  config?: Record<string, unknown>
}

export interface Department {
  id: string
  name: string
  code: string
  parent?: string | null
  is_active: boolean
  created_at?: string
}

export interface Membership {
  id: string
  user: { id: string; email: string; full_name: string }
  department?: { id: string; name: string; code: string } | null
  status: string
  roles: Role[]
  created_at?: string
}

// ---- Customers -------------------------------------------------------------
export interface Customer {
  id: string
  company?: { id: string; name: string } | null
  name: string
  email: string
  phone?: string
  type?: string
  locale?: string
  timezone?: string
}

export interface Company {
  id: string
  name: string
  domain?: string
  address?: string
}

// ---- Inquiries -------------------------------------------------------------
export type InquiryStatus =
  | 'new' | 'open' | 'pending' | 'on_hold' | 'escalated' | 'resolved' | 'closed'

export interface InquiryCategory {
  id: string
  name: string
  code: string
  description?: string
  is_active: boolean
}

export interface InquiryPriority {
  id: string
  name: string
  code?: string
  level?: number
  is_default?: boolean
  is_active?: boolean
}

export interface Inquiry {
  id: string
  ticket_number: string
  subject: string
  description: string
  language?: string
  status: InquiryStatus
  customer?: { id: string; name: string; email: string } | null
  category?: { id: string; name: string; code: string } | null
  priority?: { id: string; name: string; level?: number } | null
  department?: { id: string; name: string; code: string } | null
  assigned_agent?: { id: string; email: string; full_name: string } | null
  created_by?: { id: string; email: string; full_name: string } | null
  resolved_at?: string | null
  closed_at?: string | null
  created_at: string
  updated_at: string
}

export interface InquiryStatusHistoryEntry {
  id: string
  inquiry: string
  from_status: string
  to_status: string
  changed_by?: { id: string; email: string; full_name: string } | null
  note: string
  created_at: string
}

// ---- Communications ---------------------------------------------------------
export type MessageType = 'customer' | 'agent_reply' | 'internal'

export interface Attachment {
  id: string
  file_name: string
  file_size?: number
  content_type?: string
  created_at?: string
}

export interface Message {
  id: string
  message_type: MessageType
  content: string
  is_internal: boolean
  sender?: { id: string; email: string; full_name: string } | null
  attachments: Attachment[]
  is_read: boolean
  read_count: number
  created_at: string
  updated_at: string
}

// ---- Routing ----------------------------------------------------------------
export interface AgentSkill {
  id: string
  agent: string
  code: string
  name: string
  proficiency: number
}

export interface AgentAvailability {
  id: string
  agent: string
  weekday: number
  start_time: string
  end_time: string
  is_active: boolean
}

export type AgentStatus = 'available' | 'away' | 'offline' | 'busy'

export interface AgentProfile {
  id: string
  user: { id: string; email: string; full_name: string }
  department?: { id: string; name: string; code: string } | null
  display_name: string
  status: AgentStatus
  max_concurrent_inquiries: number
  languages: string[]
  accepts_auto_assignment: boolean
  is_active: boolean
  skills: AgentSkill[]
  current_workload: number
  created_at: string
  updated_at: string
}

export interface AssignmentHistoryEntry {
  id: string
  inquiry: string
  agent?: { id: string; email: string; full_name: string } | null
  previous_agent?: { id: string; email: string; full_name: string } | null
  assigned_by?: { id: string; email: string; full_name: string } | null
  strategy: string
  is_current: boolean
  note: string
  created_at: string
}

// ---- SLA --------------------------------------------------------------------
export interface SLAInstance {
  id: string
  inquiry: { id: string; ticket_number: string; subject: string; status: string }
  policy?: { id: string; name: string } | null
  status: 'active' | 'paused' | 'met' | 'breached' | 'cancelled'
  started_at: string
  first_response_due_at?: string | null
  resolution_due_at?: string | null
  first_responded_at?: string | null
  resolved_at?: string | null
  breached_at?: string | null
  first_response_breached: boolean
  resolution_breached: boolean
  first_response_met?: boolean | null
  resolution_met?: boolean | null
  created_at: string
}

export interface SLAReport {
  total: number
  active: number
  paused: number
  met: number
  breached: number
  cancelled: number
  warning_sent: number
  first_response_breached: number
  resolution_breached: number
  overdue: number
  met_rate: number
  breach_rate: number
  first_response_breach_rate: number
  avg_first_response_minutes: number
  avg_resolution_minutes: number
}

export interface SLAPolicy {
  id: string
  name: string
  description?: string
  is_active: boolean
  priority?: string | null
  category?: string | null
  department?: string | null
  first_response_minutes?: number | null
  resolution_minutes?: number | null
  business_hours?: { id: string; name: string } | null
  created_at?: string
}

export interface EscalationRule {
  id: string
  policy?: string | { id: string; name: string } | null
  name: string
  trigger: 'warning' | 'first_response_breach' | 'resolution_breach' | string
  order: number
  action: 'notify' | 'escalate_status' | 'reassign' | 'raise_priority' | string
  escalate_to?: { id: string; email: string; full_name: string } | null
  target_priority?: { id: string; name: string } | null
  is_active: boolean
  created_at?: string
}

export interface BusinessHours {
  id: string
  name: string
  timezone: string
  is_active: boolean
  windows?: unknown
  created_at?: string
}

// ---- Audit ------------------------------------------------------------------
export interface AuditLogEntry {
  id: string
  occurred_at: string
  category: 'status_change' | 'assignment' | string
  actor?: { id: string; email: string; full_name: string } | null
  action: string
  object_type: string
  object_id: string
  summary: string
  details?: Record<string, unknown>
}
