import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useForm } from 'react-hook-form'
import { zodResolver } from '@hookform/resolvers/zod'
import { z } from 'zod'
import {
  ArrowLeft,
  CheckCircle2,
  Download,
  Lock,
  MessageSquare,
  Paperclip,
  RotateCcw,
  Send,
  UserPlus,
} from 'lucide-react'
import { apiErrorMessage } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { isManagerOrAdmin, isStaff } from '@/lib/roles'
import {
  attachmentUrl,
  useAgentProfiles,
  useAssignmentHistory,
  useAssignInquiry,
  useInquiry,
  useInquiryAction,
  useInquiryHistory,
  useMarkMessagesRead,
  useMessages,
  usePatchInquiry,
  usePostMessage,
  useReassignInquiry,
  useSLAInstances,
  useUploadAttachment,
} from '@/lib/hooks'
import type { Message, SLAInstance } from '@/lib/types'
import {
  Avatar,
  EmptyState,
  ErrorState,
  formatDate,
  formatRelative,
  LoadingState,
  PageHeader,
  PriorityBadge,
  SLABadge,
  StatusBadge,
} from '@/components/shared'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label } from '@/components/ui/label'
import { Select, SelectItem } from '@/components/ui/select'
import { Skeleton } from '@/components/ui/skeleton'
import { Textarea } from '@/components/ui/textarea'
import { cn } from '@/lib/utils'

const messageSchema = z.object({
  content: z.string().min(1, 'Message cannot be empty').max(5000),
})
type MessageForm = z.infer<typeof messageSchema>

const STATUS_OPTIONS = [
  'new',
  'open',
  'pending',
  'on_hold',
  'escalated',
  'resolved',
  'closed',
]

export function InquiryDetailPage() {
  const { id } = useParams<{ id: string }>()
  const { user } = useAuth()
  const staff = isStaff(user)
  const canAssign = isManagerOrAdmin(user)

  const { data: inquiry, isLoading, error, refetch } = useInquiry(id)
  const backTo = staff ? '/workspace/assigned' : '/portal/inquiries'

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-6 lg:grid-cols-3">
          <Skeleton className="h-96 lg:col-span-2" />
          <Skeleton className="h-96" />
        </div>
      </div>
    )
  }
  if (error || !inquiry) {
    return (
      <ErrorState
        message={apiErrorMessage(error) || 'Inquiry not found.'}
        onRetry={() => refetch()}
      />
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <Link
          to={backTo}
          className="mb-3 inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" /> Back to inquiries
        </Link>
        <PageHeader
          title={`${inquiry.ticket_number} — ${inquiry.subject}`}
          description={`Created ${formatDate(inquiry.created_at)}${
            inquiry.customer ? ` · ${inquiry.customer.name}` : ''
          }`}
          actions={<StatusBadge status={inquiry.status} />}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <InquirySummaryCard inquiry={inquiry} />
          <ConversationPanel inquiry={inquiry} staff={staff} />
          {staff && <StatusHistoryCard inquiryId={inquiry.id} />}
        </div>
        <div className="space-y-6">
          <CustomerCard inquiry={inquiry} />
          {staff && <SLACard inquiryId={inquiry.id} />}
          {staff && <AssignmentCard inquiry={inquiry} canAssign={canAssign} />}
          {staff && canAssign && <AssignPanel inquiry={inquiry} />}
          {staff && canAssign && <StatusActionsCard inquiry={inquiry} />}
        </div>
      </div>
    </div>
  )
}

// ---- Summary -----------------------------------------------------------------
function InquirySummaryCard({ inquiry }: { inquiry: NonNullable<ReturnType<typeof useInquiry>['data']> }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Details</CardTitle>
      </CardHeader>
      <CardContent className="grid gap-4 sm:grid-cols-2">
        <Field label="Status"><StatusBadge status={inquiry.status} /></Field>
        <Field label="Priority"><PriorityBadge priority={inquiry.priority} /></Field>
        <Field label="Category">{inquiry.category?.name ?? '—'}</Field>
        <Field label="Department">{inquiry.department?.name ?? '—'}</Field>
        <Field label="Language">{inquiry.language ?? '—'}</Field>
        <Field label="Assigned Agent">
          {inquiry.assigned_agent
            ? inquiry.assigned_agent.full_name || inquiry.assigned_agent.email
            : 'Unassigned'}
        </Field>
        {inquiry.resolved_at && <Field label="Resolved">{formatDate(inquiry.resolved_at)}</Field>}
        {inquiry.closed_at && <Field label="Closed">{formatDate(inquiry.closed_at)}</Field>}
        <div className="sm:col-span-2">
          <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">Description</p>
          <p className="mt-1 whitespace-pre-wrap text-sm">{inquiry.description || '—'}</p>
        </div>
      </CardContent>
    </Card>
  )
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      <div className="mt-1 text-sm">{children}</div>
    </div>
  )
}

// ---- Conversation -------------------------------------------------------------
function ConversationPanel({ inquiry, staff }: { inquiry: { id: string }; staff: boolean }) {
  const { data: messages, isLoading } = useMessages(inquiry.id)
  const postMessage = usePostMessage(inquiry.id)
  const markRead = useMarkMessagesRead(inquiry.id)
  const upload = useUploadAttachment(inquiry.id)
  const fileRef = useRef<HTMLInputElement>(null)
  const bottomRef = useRef<HTMLDivElement>(null)
  const [mode, setMode] = useState<'reply' | 'note'>('reply')
  const [error, setError] = useState<string | null>(null)

  const { register, handleSubmit, reset, formState } = useForm<MessageForm>({
    resolver: zodResolver(messageSchema),
  })

  useEffect(() => {
    markRead.mutate()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [inquiry.id])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages?.length])

  const onSubmit = (data: MessageForm) => {
    setError(null)
    postMessage.mutate(
      {
        content: data.content,
        is_internal: staff && mode === 'note',
        message_type: staff && mode === 'note' ? 'internal' : undefined,
      },
      {
        onSuccess: () => reset(),
        onError: (e) => setError(apiErrorMessage(e)),
      },
    )
  }

  const onFile = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file || !messages?.length) return
    const lastOwn = [...messages].reverse().find((m) => !m.is_internal)
    if (!lastOwn) return
    upload.mutate(
      { messageId: lastOwn.id, file },
      { onError: (err) => setError(apiErrorMessage(err)) },
    )
    e.target.value = ''
  }

  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="flex items-center gap-2 text-base">
          <MessageSquare className="h-4 w-4" /> Conversation
        </CardTitle>
        {staff && (
          <div className="flex rounded-md border p-0.5 text-xs">
            {(['reply', 'note'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={cn(
                  'rounded px-3 py-1 font-medium',
                  mode === m ? 'bg-primary text-primary-foreground' : 'text-muted-foreground',
                )}
              >
                {m === 'reply' ? 'Reply' : 'Internal note'}
              </button>
            ))}
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {mode === 'note' && staff && (
          <Alert>
            <Lock className="h-4 w-4" />
            <AlertDescription>
              Internal notes are only visible to staff — the customer never sees them.
            </AlertDescription>
          </Alert>
        )}
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}

        <div className="max-h-[480px] space-y-4 overflow-y-auto pr-1">
          {isLoading ? (
            <LoadingState label="Loading conversation…" />
          ) : messages?.length ? (
            messages.map((m) => <MessageBubble key={m.id} message={m} inquiryId={inquiry.id} />)
          ) : (
            <EmptyState
              title="No messages yet"
              description="Start the conversation by sending a message below."
            />
          )}
          <div ref={bottomRef} />
        </div>

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-2 border-t pt-4">
          <Textarea
            placeholder={
              staff && mode === 'note'
                ? 'Write an internal note…'
                : staff
                  ? 'Write a reply to the customer…'
                  : 'Write a message…'
            }
            rows={3}
            {...register('content')}
          />
          {formState.errors.content && (
            <p className="text-xs text-destructive">{formState.errors.content.message}</p>
          )}
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              {staff && (
                <>
                  <input
                    ref={fileRef}
                    type="file"
                    className="hidden"
                    onChange={onFile}
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => fileRef.current?.click()}
                    disabled={upload.isPending}
                  >
                    <Paperclip className="h-4 w-4" /> Attach
                  </Button>
                </>
              )}
              {upload.isPending && (
                <span className="text-xs text-muted-foreground">Uploading…</span>
              )}
            </div>
            <Button type="submit" size="sm" disabled={postMessage.isPending}>
              <Send className="h-4 w-4" />
              {postMessage.isPending ? 'Sending…' : 'Send'}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  )
}

function MessageBubble({ message, inquiryId }: { message: Message; inquiryId: string }) {
  const internal = message.is_internal || message.message_type === 'internal'
  return (
    <div className={cn('flex gap-3', internal && 'rounded-lg bg-amber-50/60 p-2')}>
      <Avatar name={message.sender?.full_name} email={message.sender?.email} />
      <div className="min-w-0 flex-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">
            {message.sender?.full_name || message.sender?.email || 'System'}
          </span>
          {internal && (
            <Badge variant="warning" className="gap-1">
              <Lock className="h-3 w-3" /> Internal
            </Badge>
          )}
          {message.message_type === 'agent_reply' && !internal && (
            <Badge variant="secondary">Agent reply</Badge>
          )}
          <span className="text-xs text-muted-foreground" title={formatDate(message.created_at)}>
            {formatRelative(message.created_at)}
          </span>
        </div>
        <p className="mt-1 whitespace-pre-wrap text-sm">{message.content}</p>
        {message.attachments?.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {message.attachments.map((a) => (
              <a
                key={a.id}
                href={attachmentUrl(inquiryId, a.id)}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 rounded border bg-background px-2 py-1 text-xs hover:bg-accent"
              >
                <Download className="h-3 w-3" /> {a.file_name}
              </a>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

// ---- Status history --------------------------------------------------------------
function StatusHistoryCard({ inquiryId }: { inquiryId: string }) {
  const { data, isLoading } = useInquiryHistory(inquiryId)
  const entries = data?.results ?? []
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Status History</CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <LoadingState />
        ) : entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">No status changes yet.</p>
        ) : (
          <ol className="relative space-y-4 border-l pl-4">
            {entries.map((h) => (
              <li key={h.id} className="relative">
                <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full border-2 border-primary bg-background" />
                <p className="text-sm">
                  <span className="font-medium">{h.from_status || '—'}</span>
                  {' → '}
                  <span className="font-medium">{h.to_status}</span>
                </p>
                <p className="text-xs text-muted-foreground">
                  {h.changed_by?.full_name || h.changed_by?.email || 'System'} ·{' '}
                  {formatDate(h.created_at)}
                </p>
                {h.note && <p className="mt-1 text-xs text-muted-foreground">{h.note}</p>}
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  )
}

// ---- Sidebar cards -----------------------------------------------------------------
function CustomerCard({ inquiry }: { inquiry: { customer?: { id: string; name: string; email: string } | null; created_by?: { full_name: string; email: string } | null } }) {
  const c = inquiry.customer
  const creator = inquiry.created_by
  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Customer</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {c ? (
          <>
            <div className="flex items-center gap-3">
              <Avatar name={c.name} email={c.email} className="h-10 w-10" />
              <div>
                <p className="text-sm font-medium">{c.name}</p>
                <p className="text-xs text-muted-foreground">{c.email}</p>
              </div>
            </div>
            {creator && creator.email !== c.email && (
              <p className="text-xs text-muted-foreground">
                Raised by {creator.full_name || creator.email}
              </p>
            )}
          </>
        ) : (
          <p className="text-sm text-muted-foreground">
            {creator ? `Raised by ${creator.full_name || creator.email}` : 'No customer linked.'}
          </p>
        )}
      </CardContent>
    </Card>
  )
}

function SLACard({ inquiryId }: { inquiryId: string }) {
  const { data: instances } = useSLAInstances()
  const instance = (instances ?? []).find((i) => i.inquiry?.id === inquiryId) as SLAInstance | undefined
  if (!instance) {
    return (
      <Card>
        <CardHeader>
          <CardTitle className="text-base">SLA</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">No SLA clock is running for this inquiry.</p>
        </CardContent>
      </Card>
    )
  }
  return (
    <Card>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle className="text-base">SLA</CardTitle>
        <SLABadge status={instance.status} />
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        {instance.policy && <p className="text-muted-foreground">Policy: {instance.policy.name}</p>}
        <div className="flex justify-between">
          <span className="text-muted-foreground">First response due</span>
          <span className={instance.first_response_breached ? 'font-medium text-destructive' : ''}>
            {formatDate(instance.first_response_due_at)}
          </span>
        </div>
        <div className="flex justify-between">
          <span className="text-muted-foreground">Resolution due</span>
          <span className={instance.resolution_breached ? 'font-medium text-destructive' : ''}>
            {formatDate(instance.resolution_due_at)}
          </span>
        </div>
        {instance.first_responded_at && (
          <div className="flex justify-between">
            <span className="text-muted-foreground">First responded</span>
            <span>{formatDate(instance.first_responded_at)}</span>
          </div>
        )}
        {instance.breached_at && (
          <div className="flex justify-between">
            <span className="text-muted-foreground">Breached</span>
            <span className="font-medium text-destructive">{formatDate(instance.breached_at)}</span>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function AssignmentCard({ inquiry, canAssign }: { inquiry: { id: string; assigned_agent?: { id: string; email: string; full_name: string } | null }; canAssign: boolean }) {
  const { data: history } = useAssignmentHistory(inquiry.id)
  const entries = history ?? []
  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <UserPlus className="h-4 w-4" /> Assignment
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm">
          Current:{' '}
          <span className="font-medium">
            {inquiry.assigned_agent?.full_name || inquiry.assigned_agent?.email || 'Unassigned'}
          </span>
        </p>
        {entries.length > 0 && (
          <ol className="space-y-2 border-l pl-3">
            {entries.slice(0, 5).map((h) => (
              <li key={h.id} className="text-xs">
                <p className="font-medium">
                  {h.previous_agent ? `${h.previous_agent.full_name || h.previous_agent.email} → ` : ''}
                  {h.agent ? h.agent.full_name || h.agent.email : 'Unassigned'}
                </p>
                <p className="text-muted-foreground">
                  {h.strategy} · {formatRelative(h.created_at)}
                </p>
              </li>
            ))}
          </ol>
        )}
        {!canAssign && entries.length === 0 && (
          <p className="text-xs text-muted-foreground">Assignment history appears here.</p>
        )}
      </CardContent>
    </Card>
  )
}

function StatusActionsCard({ inquiry }: { inquiry: { id: string; status: string } }) {
  const action = useInquiryAction()
  const patch = usePatchInquiry()
  const [status, setStatus] = useState(inquiry.status)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => setStatus(inquiry.status), [inquiry.status])

  const run = (fn: () => void) => {
    setError(null)
    fn()
  }

  const closed = ['resolved', 'closed'].includes(inquiry.status)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">Actions</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        {!closed && (
          <div className="space-y-2">
            <Label htmlFor="status-select">Change status</Label>
            <div className="flex gap-2">
              <Select
                id="status-select"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                {STATUS_OPTIONS.map((s) => (
                  <SelectItem key={s} value={s}>
                    {s.replace('_', ' ')}
                  </SelectItem>
                ))}
              </Select>
              <Button
                variant="outline"
                disabled={patch.isPending || status === inquiry.status}
                onClick={() =>
                  run(() =>
                    patch.mutate(
                      { id: inquiry.id, status },
                      { onError: (e) => setError(apiErrorMessage(e)) },
                    ),
                  )
                }
              >
                Update
              </Button>
            </div>
          </div>
        )}
        <div className="flex flex-wrap gap-2">
          {inquiry.status !== 'resolved' && !closed && (
            <Button
              size="sm"
              variant="secondary"
              disabled={action.isPending}
              onClick={() =>
                run(() =>
                  action.mutate(
                    { id: inquiry.id, action: 'resolve' },
                    { onError: (e) => setError(apiErrorMessage(e)) },
                  ),
                )
              }
            >
              <CheckCircle2 className="h-4 w-4" /> Resolve
            </Button>
          )}
          {inquiry.status === 'resolved' && (
            <Button
              size="sm"
              variant="secondary"
              disabled={action.isPending}
              onClick={() =>
                run(() =>
                  action.mutate(
                    { id: inquiry.id, action: 'close' },
                    { onError: (e) => setError(apiErrorMessage(e)) },
                  ),
                )
              }
            >
              Close inquiry
            </Button>
          )}
          {closed && inquiry.status === 'closed' && (
            <Button
              size="sm"
              variant="outline"
              disabled={action.isPending}
              onClick={() =>
                run(() =>
                  action.mutate(
                    { id: inquiry.id, action: 'reopen' },
                    { onError: (e) => setError(apiErrorMessage(e)) },
                  ),
                )
              }
            >
              <RotateCcw className="h-4 w-4" /> Reopen
            </Button>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

// ---- Assign / reassign (lead & above) -----------------------------------------------
export function AssignPanel({ inquiry }: { inquiry: { id: string; assigned_agent?: { id: string } | null } }) {
  const { data: profiles } = useAgentProfiles()
  const assign = useAssignInquiry()
  const reassign = useReassignInquiry()
  const [agentId, setAgentId] = useState('')
  const [strategy, setStrategy] = useState('manual')
  const [error, setError] = useState<string | null>(null)

  const agents = (profiles ?? []).filter((p) => p.is_active)
  const isReassign = !!inquiry.assigned_agent
  const mutation = isReassign ? reassign : assign

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-base">{isReassign ? 'Reassign' : 'Assign'} inquiry</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {error && (
          <Alert variant="destructive">
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
        <div>
          <Label>Strategy</Label>
          <Select value={strategy} onChange={(e) => setStrategy(e.target.value)}>
            <SelectItem value="manual">Manual</SelectItem>
            <SelectItem value="round_robin">Round robin</SelectItem>
            <SelectItem value="least_workload">Least workload</SelectItem>
            <SelectItem value="skill_based">Skill-based</SelectItem>
          </Select>
        </div>
        {strategy === 'manual' && (
          <div>
            <Label>Agent</Label>
            <Select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
              <SelectItem value="">Select an agent…</SelectItem>
              {agents.map((p) => (
                <SelectItem key={p.id} value={p.user.id}>
                  {p.display_name || p.user.full_name || p.user.email} ({p.current_workload} active)
                </SelectItem>
              ))}
            </Select>
          </div>
        )}
        <Button
          size="sm"
          disabled={mutation.isPending || (strategy === 'manual' && !agentId)}
          onClick={() => {
            setError(null)
            mutation.mutate(
              {
                id: inquiry.id,
                strategy,
                agent: strategy === 'manual' ? agentId : undefined,
              },
              { onError: (e) => setError(apiErrorMessage(e)) },
            )
          }}
        >
          {isReassign ? 'Reassign' : 'Assign'}
        </Button>
      </CardContent>
    </Card>
  )
}
