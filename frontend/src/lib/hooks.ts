import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from './api'
import type {
  AgentAvailability,
  AgentProfile,
  AgentSkill,
  AssignmentHistoryEntry,
  AuditLogEntry,
  BusinessHours,
  Company,
  Customer,
  Department,
  EscalationRule,
  Inquiry,
  InquiryCategory,
  InquiryPriority,
  InquiryStatusHistoryEntry,
  Membership,
  Message,
  Paginated,
  SLAInstance,
  SLAPolicy,
  SLAReport,
  Tenant,
  User,
} from './types'

// ---- Tenancy ----------------------------------------------------------------
export function useTenantCurrent() {
  return useQuery({
    queryKey: ['tenant', 'current'],
    queryFn: async () => (await api.get<Tenant>('/tenants/current/')).data,
    retry: false,
    staleTime: 60_000,
  })
}

export function useTenants() {
  return useQuery({
    queryKey: ['tenants'],
    queryFn: async () => (await api.get<Paginated<Tenant>>('/tenants/')).data,
  })
}

export function useDepartments() {
  return useQuery({
    queryKey: ['departments'],
    queryFn: async () =>
      (await api.get<Paginated<Department>>('/departments/')).data.results,
  })
}

export function useCreateDepartment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (data: Partial<Department>) =>
      (await api.post('/departments/', data)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['departments'] }),
  })
}

export function useUpdateDepartment() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, ...data }: Partial<Department> & { id: string }) =>
      (await api.patch(`/departments/${id}/`, data)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['departments'] }),
  })
}

export function useMemberships() {
  return useQuery({
    queryKey: ['memberships'],
    queryFn: async () =>
      (await api.get<Paginated<Membership>>('/memberships/')).data.results,
  })
}

// ---- Customers ---------------------------------------------------------------
export function useCustomers() {
  return useQuery({
    queryKey: ['customers'],
    queryFn: async () =>
      (await api.get<Paginated<Customer>>('/customers/')).data.results,
  })
}

export function useCompanies() {
  return useQuery({
    queryKey: ['companies'],
    queryFn: async () =>
      (await api.get<Paginated<Company>>('/companies/')).data.results,
  })
}

// ---- Inquiries ---------------------------------------------------------------
export interface InquiryFilters {
  status?: string
  priority?: string
  category?: string
  department?: string
  assigned_agent?: string
  customer?: string
  search?: string
  page?: number
  page_size?: number
  ordering?: string
}

export function useInquiries(filters: InquiryFilters = {}, enabled = true) {
  return useQuery({
    queryKey: ['inquiries', filters],
    queryFn: async () => {
      const params: Record<string, unknown> = { ...filters }
      const { data } = await api.get<Paginated<Inquiry>>('/inquiries/', {
        params,
      })
      return data
    },
    enabled,
  })
}

export function useInquiry(id?: string) {
  return useQuery({
    queryKey: ['inquiry', id],
    queryFn: async () => (await api.get<Inquiry>(`/inquiries/${id}/`)).data,
    enabled: !!id,
  })
}

export function useInquiryHistory(id?: string) {
  return useQuery({
    queryKey: ['inquiry-history', id],
    queryFn: async () =>
      (await api.get<Paginated<InquiryStatusHistoryEntry>>(`/inquiries/${id}/history/`)).data,
    enabled: !!id,
  })
}

export function useCreateInquiry() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (data: Record<string, unknown>) =>
      (await api.post<Inquiry>('/inquiries/', data)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['inquiries'] }),
  })
}

export function usePatchInquiry() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, ...data }: Record<string, unknown> & { id: string }) =>
      (await api.patch<Inquiry>(`/inquiries/${id}/`, data)).data,
    onSuccess: (_d, vars) => {
      qc.invalidateQueries({ queryKey: ['inquiries'] })
      qc.invalidateQueries({ queryKey: ['inquiry', vars.id] })
    },
  })
}

export function useInquiryAction() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      id,
      action,
      note,
    }: {
      id: string
      action: 'resolve' | 'close' | 'reopen'
      note?: string
    }) => {
      if (action === 'reopen') {
        return (await api.patch<Inquiry>(`/inquiries/${id}/`, { status: 'open' })).data
      }
      return (await api.post<Inquiry>(`/inquiries/${id}/${action}/`, { note: note ?? '' })).data
    },
    onSuccess: (_d, vars) => {
      qc.invalidateQueries({ queryKey: ['inquiries'] })
      qc.invalidateQueries({ queryKey: ['inquiry', vars.id] })
      qc.invalidateQueries({ queryKey: ['inquiry-history', vars.id] })
      qc.invalidateQueries({ queryKey: ['sla-instances'] })
    },
  })
}

export function useInquiryCategories() {
  return useQuery({
    queryKey: ['inquiry-categories'],
    queryFn: async () =>
      (await api.get<Paginated<InquiryCategory>>('/inquiry-categories/')).data.results,
  })
}

export function useInquiryPriorities() {
  return useQuery({
    queryKey: ['inquiry-priorities'],
    queryFn: async () =>
      (await api.get<Paginated<InquiryPriority>>('/inquiry-priorities/')).data.results,
  })
}

// ---- Communications ------------------------------------------------------------
export function useMessages(inquiryId?: string) {
  return useQuery({
    queryKey: ['messages', inquiryId],
    queryFn: async () =>
      (await api.get<Paginated<Message>>(`/inquiries/${inquiryId}/messages/`)).data.results,
    enabled: !!inquiryId,
  })
}

export function usePostMessage(inquiryId?: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (data: {
      content: string
      message_type?: string
      is_internal?: boolean
    }) =>
      (await api.post<Message>(`/inquiries/${inquiryId}/messages/`, data)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['messages', inquiryId] })
      qc.invalidateQueries({ queryKey: ['inquiries'] })
    },
  })
}

export function useMarkMessagesRead(inquiryId?: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async () =>
      api.post(`/inquiries/${inquiryId}/messages/read/`),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ['messages', inquiryId] }),
  })
}

export function useUploadAttachment(inquiryId?: string) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ messageId, file }: { messageId: string; file: File }) => {
      const form = new FormData()
      form.append('message', messageId)
      form.append('file', file)
      return api.post(`/inquiries/${inquiryId}/attachments/`, form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['messages', inquiryId] }),
  })
}

export function attachmentUrl(inquiryId: string, attachmentId: string) {
  return `${api.defaults.baseURL}/inquiries/${inquiryId}/attachments/${attachmentId}/download/`
}

// ---- Routing --------------------------------------------------------------------
export function useAgentProfiles() {
  return useQuery({
    queryKey: ['agent-profiles'],
    queryFn: async () =>
      (await api.get<Paginated<AgentProfile>>('/agent-profiles/')).data.results,
  })
}

export function useAgentProfileMutations() {
  const qc = useQueryClient()
  const invalidate = () => qc.invalidateQueries({ queryKey: ['agent-profiles'] })
  return {
    create: useMutation({
      mutationFn: async (data: Record<string, unknown>) =>
        (await api.post('/agent-profiles/', data)).data,
      onSuccess: invalidate,
    }),
    update: useMutation({
      mutationFn: async ({ id, ...data }: Record<string, unknown> & { id: string }) =>
        (await api.patch(`/agent-profiles/${id}/`, data)).data,
      onSuccess: invalidate,
    }),
  }
}

export function useAgentSkills(agentId?: string) {
  return useQuery({
    queryKey: ['agent-skills', agentId],
    queryFn: async () =>
      (
        await api.get<Paginated<AgentSkill>>('/agent-skills/', {
          params: agentId ? { agent: agentId } : {},
        })
      ).data.results,
  })
}

export function useAgentAvailability(agentId?: string) {
  return useQuery({
    queryKey: ['agent-availability', agentId],
    queryFn: async () =>
      (
        await api.get<Paginated<AgentAvailability>>('/agent-availability/', {
          params: agentId ? { agent: agentId } : {},
        })
      ).data.results,
  })
}

export function useAssignmentHistory(inquiryId?: string) {
  return useQuery({
    queryKey: ['assignment-history', inquiryId],
    queryFn: async () =>
      (
        await api.get<Paginated<AssignmentHistoryEntry>>(
          `/inquiries/${inquiryId}/assignment-history/`,
        )
      ).data.results,
    enabled: !!inquiryId,
  })
}

export function useAssignInquiry() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      id,
      ...data
    }: {
      id: string
      strategy?: string
      agent?: string | null
      note?: string
    }) => (await api.post(`/inquiries/${id}/assign/`, data)).data,
    onSuccess: (_d, vars) => {
      qc.invalidateQueries({ queryKey: ['inquiries'] })
      qc.invalidateQueries({ queryKey: ['inquiry', vars.id] })
      qc.invalidateQueries({ queryKey: ['assignment-history', vars.id] })
    },
  })
}

export function useReassignInquiry() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      id,
      ...data
    }: {
      id: string
      strategy?: string
      agent?: string | null
      note?: string
    }) => (await api.post(`/inquiries/${id}/reassign/`, data)).data,
    onSuccess: (_d, vars) => {
      qc.invalidateQueries({ queryKey: ['inquiries'] })
      qc.invalidateQueries({ queryKey: ['inquiry', vars.id] })
      qc.invalidateQueries({ queryKey: ['assignment-history', vars.id] })
    },
  })
}

// ---- SLA -------------------------------------------------------------------------
export function useSLAInstances() {
  return useQuery({
    queryKey: ['sla-instances'],
    queryFn: async () =>
      (await api.get<Paginated<SLAInstance>>('/sla/instances/')).data.results,
  })
}

export function useSLAReport() {
  return useQuery({
    queryKey: ['sla-report'],
    queryFn: async () => (await api.get<SLAReport>('/sla/report/')).data,
    retry: false,
  })
}

export function useSLAPolicies() {
  return useQuery({
    queryKey: ['sla-policies'],
    queryFn: async () =>
      (await api.get<Paginated<SLAPolicy>>('/sla/policies/')).data.results,
    retry: false,
  })
}

export function useEscalationRules() {
  return useQuery({
    queryKey: ['escalation-rules'],
    queryFn: async () =>
      (await api.get<Paginated<EscalationRule>>('/sla/escalation-rules/')).data.results,
    retry: false,
  })
}

export function useCreateEscalationRule() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (data: Record<string, unknown>) =>
      (await api.post('/sla/escalation-rules/', data)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ['escalation-rules'] }),
  })
}

export function useBusinessHours() {
  return useQuery({
    queryKey: ['business-hours'],
    queryFn: async () =>
      (await api.get<Paginated<BusinessHours>>('/sla/business-hours/')).data.results,
    retry: false,
  })
}

// ---- Users / RBAC -------------------------------------------------------------------
export function useUsers() {
  return useQuery({
    queryKey: ['users'],
    queryFn: async () =>
      (await api.get<Paginated<User>>('/users/')).data.results,
    retry: false,
  })
}

export function useUserMutations() {
  const qc = useQueryClient()
  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['users'] })
    qc.invalidateQueries({ queryKey: ['memberships'] })
  }
  return {
    setRoles: useMutation({
      mutationFn: async ({ id, codes }: { id: string; codes: string[] }) =>
        (await api.post(`/users/${id}/roles/`, { codes })).data,
      onSuccess: invalidate,
    }),
    activate: useMutation({
      mutationFn: async ({ id, active }: { id: string; active: boolean }) =>
        (await api.post(`/users/${id}/${active ? 'activate' : 'deactivate'}/`)).data,
      onSuccess: invalidate,
    }),
  }
}

export function useRoles() {
  return useQuery({
    queryKey: ['roles'],
    queryFn: async () =>
      (await api.get<Paginated<{ id: string; code: string; name: string }>>('/roles/')).data.results,
    retry: false,
  })
}

// ---- Audit ----------------------------------------------------------------------------
export function useAuditLogs() {
  return useQuery({
    queryKey: ['audit-logs'],
    queryFn: async () =>
      (await api.get<Paginated<AuditLogEntry>>('/audit-logs/')).data,
    retry: false,
  })
}
