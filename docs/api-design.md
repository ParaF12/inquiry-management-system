# Enterprise Inquiry Management System — API Design

> **Phase:** 1 — System Architecture & Technical Planning (§1–§8)
> **Implemented:** Phase 3 — Authentication & Authorization (§9) · Phase 4 — Multi-Tenancy
> ([tenant-isolation.md](tenant-isolation.md)) · Phase 5 — Core Inquiry Management (§10)
> **Style:** REST / JSON · versioned · tenant-scoped · OpenAPI 3 contract-first
> **Version:** 1.0

---

## 1. Django Application Modules & Project Layout

Single Django project, one app per bounded context (modular monolith). Each app follows the same
internal layering so it can later be extracted into a service if required.

```text
backend/
  config/                     # project settings, urls, ASGI/WSGI, celery app, routing
  apps/
    core/                     # base models, tenant context, outbox, pagination, exceptions
    tenants/                  # tenant lifecycle, settings, domains
    accounts/                 # custom user, auth, membership, profiles
    rbac/                     # roles, permissions, policy checks, DRF permission classes
    customers/                # companies, customers, contacts, custom fields
    inquiries/                # ticket core, lifecycle, comments, attachments, timeline
    routing/                  # teams, skills, queues, assignment strategies
    sla/                      # policies, calendars, timer evaluation
    workflows/                # escalation rules, state transitions, automation
    communications/           # conversations, channels, message delivery
    notifications/            # templates, dispatch, preferences, delivery tracking
    reporting/                # aggregation services, materialized views, exports
    audit/                    # audit log writers, readers, retention
    integrations/             # inbound email, webhooks, external adapters
  api/                        # URL routing, version packages, schema, docs
  tests/
```

### 1.1 Standard app internals

```text
apps/<module>/
  models.py            # persistence + tenant-aware managers
  selectors.py         # read/query functions (no business logic)
  services.py          # write/use-case orchestration (transactions, events)
  events.py            # domain event definitions (published via outbox)
  handlers.py          # subscribers to other modules' events
  serializers.py       # DRF input/output serialization (in api/ or here)
  permissions.py       # module-specific DRF permission classes
  tasks.py             # Celery tasks (async side effects)
  views.py / viewsets.py
  urls.py
  migrations/
```

**Rules**
- Cross-module calls go through `services.py` / `selectors.py` **only** — never import another
  app's models directly.
- Side effects (notify, escalate, index) are triggered by **events**, not inline calls.
- API layer contains no business rules; it validates and delegates to services.

### 1.2 Module interface (example)

```text
inquiries.services.create_ticket(actor, tenant, payload) -> Ticket
inquiries.selectors.list_tickets(tenant, filters) -> QuerySet
inquiries.events.TicketAssigned(ticket_id, agent_id, strategy)
routing.services.assign_ticket(ticket, strategy) -> Assignment
sla.services.attach_policy(ticket) -> TicketSla
```

---

## 2. API Conventions

| Aspect | Convention |
|---|---|
| Base path | `/api/v1/` (URL-path versioning; breaking changes → `/api/v2/`) |
| Format | JSON (`application/json`), UTF-8 |
| Naming | plural, kebab/lower-case resources (`/tickets`, `/sla-policies`) |
| Casing | `snake_case` fields (DB-aligned), documented in OpenAPI |
| IDs | UUID strings |
| Timestamps | ISO-8601 UTC (`2026-01-01T10:00:00Z`); tenant TZ rendered client-side |
| Pagination | cursor-based for large lists (`?cursor=&limit=`), page-number for small admin lists |
| Filtering | query params (`?status=open&priority=high&assignee=me`) |
| Sorting | `?ordering=-created_at` |
| Sparse fields | `?fields=id,subject,status` (optional optimization) |
| Errors | RFC 7807 problem-details envelope (see §6) |
| Idempotency | `Idempotency-Key` header required on create/pay-like POSTs |
| Concurrency | `If-Match` / row `version` on mutable resources (optimistic locking) |
| Rate limit | response headers `X-RateLimit-Limit/Remaining/Reset` |

### 2.1 Standard response envelopes

Single resource:
```json
{ "data": { "id": "…", "type": "ticket", "attributes": { … }, "relationships": { … } } }
```

Collection:
```json
{
  "data": [ … ],
  "meta": { "count": 1234, "next_cursor": "…", "prev_cursor": null }
}
```

---

## 3. Authentication & Tenant Context

- **Customer/Agent/Leader/Manager/Admin (SPA):** OAuth2/JWT — short-lived **access token** (≈15 min)
  + rotating **refresh token**. Access token carries `sub`, `memberships[]` (tenant + roles), `exp`.
- **Machine-to-machine / integrations:** scoped API tokens (per tenant) with granular scopes.
- **Tenant resolution (in priority order):**
  1. `X-Tenant-Id` header (validated against the user's memberships), else
  2. subdomain (`acme.api.ims.example.com`), else
  3. JWT `active_tenant` claim (single-tenant users).
- Missing/invalid tenant context → `400`/`403`; RLS guarantees no cross-tenant leakage even if a
  handler is misconfigured.

Endpoints:

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/auth/token/` | Obtain access+refresh (credentials) |
| POST | `/api/v1/auth/token/refresh/` | Rotate access token |
| POST | `/api/v1/auth/logout/` | Revoke refresh token |
| POST | `/api/v1/auth/mfa/verify/` | Complete MFA challenge |
| GET | `/api/v1/auth/me/` | Current user + memberships + active tenant |

---

## 4. Resource Endpoints (v1)

### 4.1 Tenants & Identity

| Method | Path | Role(s) | Notes |
|---|---|---|---|
| GET/POST | `/tenants` | SysAdmin | platform-scoped |
| GET/PATCH | `/tenants/{id}` | SysAdmin | settings, branding |
| POST | `/tenants/{id}/suspend` | SysAdmin | |
| GET/POST | `/users` | Admin/Manager | within tenant |
| GET/PATCH | `/users/{id}` | Admin | |
| GET/POST | `/memberships` | Admin | user↔tenant + roles |
| POST | `/memberships/{id}/roles` | Admin | assign role |
| GET/POST | `/roles` | Admin | tenant-custom roles |
| GET | `/permissions` | Admin | catalogue (read-only) |

### 4.2 Customers

| Method | Path | Role(s) |
|---|---|---|
| GET/POST | `/customers` | Agent+ |
| GET/PATCH/DELETE | `/customers/{id}` | Agent+ |
| POST | `/customers/{id}/merge` | Manager |
| GET | `/customers/{id}/timeline` | Agent+ |
| GET/POST | `/companies` | Agent+ |

### 4.3 Inquiries / Tickets

| Method | Path | Role(s) | Notes |
|---|---|---|---|
| GET/POST | `/tickets` | Agent+, Customer (create/view own) | cursor paginated |
| GET/PATCH | `/tickets/{id}` | scoped | |
| POST | `/tickets/{id}/comments` | scoped | `visibility: public\|internal` |
| GET | `/tickets/{id}/comments` | scoped | hides internal notes from customers |
| GET | `/tickets/{id}/activity` | Agent+ | immutable timeline |
| POST | `/tickets/{id}/assign` | Leader+ | manual assignment |
| POST | `/tickets/{id}/reassign` | Leader+ | |
| POST | `/tickets/{id}/status` | Agent+ | state transition (validated) |
| POST | `/tickets/{id}/priority` | Agent+ | |
| POST | `/tickets/{id}/tags` | Agent+ | |
| POST | `/tickets/{id}/attachments` | scoped | multipart |
| POST | `/tickets/bulk` | Leader+ | bulk assign/status/tag |
| POST | `/tickets/{id}/merge` | Manager | link/merge |
| GET | `/tickets/search` | scoped | FTS |

### 4.4 Routing

| Method | Path | Role(s) |
|---|---|---|
| GET/POST | `/teams`, `/teams/{id}/members` | Manager |
| GET/POST | `/skills` | Manager |
| GET/POST | `/agents` (profiles) | Manager |
| GET/PATCH | `/agents/{id}/availability` | Agent/Leader |
| GET/POST | `/queues` | Manager |
| POST | `/tickets/{id}/route/auto` | system/Leader |

### 4.5 SLA

| Method | Path | Role(s) |
|---|---|---|
| GET/POST | `/sla-policies` | Manager |
| GET/PATCH | `/sla-policies/{id}` | Manager |
| GET/POST | `/business-calendars` | Manager |
| GET | `/tickets/{id}/sla` | Agent+ |
| POST | `/tickets/{id}/sla/pause` \| `/resume` | Agent+ |

### 4.6 Escalation / Workflows

| Method | Path | Role(s) |
|---|---|---|
| GET/POST | `/escalation-rules` | Leader+ |
| GET/PATCH | `/escalation-rules/{id}` | Leader+ |
| GET | `/tickets/{id}/escalations` | Agent+ |
| POST | `/tickets/{id}/escalate` | Agent+ (manual) |

### 4.7 Communications

| Method | Path | Role(s) |
|---|---|---|
| GET | `/tickets/{id}/conversation` | scoped |
| POST | `/tickets/{id}/messages` | scoped | send reply |
| GET/POST | `/channels` | Manager | channel config |
| POST | `/webhooks/inbound-email` | machine | provider callback |

### 4.8 Notifications

| Method | Path | Role(s) |
|---|---|---|
| GET | `/notifications` | self | in-app inbox |
| POST | `/notifications/{id}/read` | self |
| GET | `/notifications/unread-count` | self |
| GET/PATCH | `/notification-preferences` | self |
| GET/POST | `/notification-templates` | Admin |

### 4.9 Reporting & Analytics

| Method | Path | Role(s) |
|---|---|---|
| GET | `/reports/tickets/summary` | Leader+ |
| GET | `/reports/sla/compliance` | Leader+ |
| GET | `/reports/agents/performance` | Leader+ |
| GET | `/reports/trends` | Leader+ |
| POST | `/reports/export` | Leader+ (async job) |
| GET/POST | `/reports/schedules` | Manager |

### 4.10 Audit

| Method | Path | Role(s) |
|---|---|---|
| GET | `/audit-logs` | Manager+ |
| GET | `/audit-logs/{id}` | Manager+ |
| POST | `/audit-logs/export` | Admin |

### 4.11 System

| Method | Path | Notes |
|---|---|---|
| GET | `/health/live` `/health/ready` | no auth |
| GET | `/api/schema/` | OpenAPI 3 JSON |
| GET | `/api/docs/` | Swagger/Redoc UI |

---

## 5. Realtime (WebSocket)

Django Channels over Redis. Channels are tenant-scoped and permission-checked on subscribe.

| Channel | Events | Consumers |
|---|---|---|
| `ticket.{id}` | new comment, status change, assignment, SLA change | participants |
| `user.{id}` | notifications, mentions | self |
| `queue.{id}` | ticket created, SLA at-risk | team members |
| `tenant.{id}` | broadcast/announcements | admins |

Fallback: SSE or polling for restricted environments.

---

## 6. Error Model (RFC 7807)

```json
{
  "type": "https://ims.example.com/errors/validation",
  "title": "Validation failed",
  "status": 400,
  "detail": "One or more fields are invalid.",
  "instance": "/api/v1/tickets",
  "errors": [
    { "field": "priority", "code": "invalid_choice", "message": "Must be low|medium|high|urgent." }
  ],
  "trace_id": "b1e2…"
}
```

Standard status codes: `400` validation, `401` unauthenticated, `403` forbidden (incl. tenant/scope),
`404` not found (also used to hide cross-tenant existence), `409` conflict/state error,
`422` semantic error, `429` throttled, `500` server error.

---

## 7. Cross-Cutting API Concerns

| Concern | Design |
|---|---|
| Versioning | URL path `/api/v1/`; deprecation via `Sunset`/`Deprecation` headers |
| Permissions | DRF permission classes composed of role + object-level + tenant checks (deny-by-default) |
| Throttling | per-user + per-tenant + per-endpoint scopes via Redis |
| Idempotency | `Idempotency-Key` stored in Redis with TTL; replays return original response |
| Optimistic locking | `version` field + `If-Match` on mutable resources |
| Validation | serializer + domain-level validation (state transitions rejected at service layer) |
| Filtering scope | customers see only own; agents see queue/team; enforced by selectors + RLS |
| Async operations | long jobs (export, bulk) return `202 Accepted` + job resource to poll |
| Contract | OpenAPI 3 generated from DRF; TypeScript client/types generated in CI |

---

## 8. API ↔ Module Traceability

| API group | Owning module | Primary services |
|---|---|---|
| `/auth`, `/users`, `/memberships` | accounts, rbac | AuthService, MembershipService |
| `/tenants` | tenants | TenantService |
| `/customers`, `/companies` | customers | CustomerService |
| `/tickets` | inquiries | TicketService, CommentService |
| `/teams`, `/queues`, `/agents` | routing | RoutingService |
| `/sla-policies`, `/business-calendars` | sla | SlaService |
| `/escalation-rules` | workflows | EscalationService |
| `/conversation`, `/messages`, `/channels` | communications | CommunicationService |
| `/notifications` | notifications | NotificationService |
| `/reports` | reporting | ReportingService |
| `/audit-logs` | audit | AuditService |

---

## 9. Phase 3 — Implemented Authentication & Authorization (v1)

This section documents the **implemented** identity and access-control surface. It supersedes the
forward-looking entries in §3 for the endpoints it covers; tenancy (`X-Tenant-Id`, memberships) is
still deferred (see `database-erd.md`).

- **Auth scheme:** JWT bearer (`Authorization: Bearer <access>`). Access token TTL ≈ 15 min; refresh
  token TTL 7 days, **rotated** on every refresh with blacklist-based reuse detection.
- **Password hashing:** Argon2 (PBKDF2 fallbacks) via Django's password hashers.
- **Deny-by-default:** `IsAuthenticated` is the project default; only explicitly listed endpoints are
  public.

### 9.1 Auth endpoints (`/api/v1/auth/`)

| Method | Path | Auth | Throttle scope | Success |
|---|---|---|---|---|
| POST | `/api/v1/auth/register/` | public | `register` (10/hour) | `201` |
| POST | `/api/v1/auth/token/` | public | `login` (10/min) | `200` |
| POST | `/api/v1/auth/token/refresh/` | public | `token_refresh` (30/min) | `200` |
| POST | `/api/v1/auth/logout/` | public | — | `205` |
| GET | `/api/v1/auth/me/` | Bearer | — | `200` |
| PATCH | `/api/v1/auth/me/` | Bearer | — | `200` |
| POST | `/api/v1/auth/me/password/` | Bearer | — | `204` |
| POST | `/api/v1/auth/password-reset/` | public | `password_reset` (5/hour) | `202` |
| POST | `/api/v1/auth/password-reset/confirm/` | public | `password_reset` (5/hour) | `200` |

**Register** — `{ email, full_name?, password, password_confirm }` → `201` with the user profile.
Email is normalised; a Customer role is granted automatically.

**Login** — `{ email, password }` → `200`:
```json
{
  "access": "<jwt>",
  "refresh": "<jwt>",
  "user": { "id": "…", "email": "…", "full_name": "…", "roles": ["customer"], "is_active": true }
}
```
Inactive accounts and bad credentials both return `401` (no account-existence disclosure).

**Token refresh** — `{ refresh }` → `200` with a new `access` **and** a rotated `refresh`. The
presented refresh token is blacklisted; replaying it returns `401`.

**Logout** — `{ refresh }` → `205`; the refresh token is blacklisted server-side.

**Password reset** — request always returns `202` (even for unknown emails) to avoid leaking account
existence; confirm takes `{ uid, token, new_password, new_password_confirm }` and revokes existing
tokens on success.

### 9.2 User management (`/api/v1/users/`)

Restricted to **Manager / System Administrator** (`IsManagerOrAdmin`).

| Method | Path | Notes |
|---|---|---|
| GET | `/api/v1/users/` | list users (search `?search=`, filter `?is_active=`) |
| GET | `/api/v1/users/{id}/` | retrieve a user (with role objects) |
| POST | `/api/v1/users/{id}/activate/` | activate an account |
| POST | `/api/v1/users/{id}/deactivate/` | deactivate + revoke tokens (`400` if self) |
| POST | `/api/v1/users/{id}/roles/` | replace roles `{ "roles": ["support_agent"] }` |

### 9.3 Roles & permissions (`/api/v1/roles/`, `/api/v1/permissions/`)

Restricted to **Manager / System Administrator**.

| Method | Path | Notes |
|---|---|---|
| GET/POST | `/api/v1/roles/` | list / create a role |
| GET/PATCH/PUT/DELETE | `/api/v1/roles/{id}/` | retrieve / update / delete (system roles cannot be deleted → `400`) |
| POST | `/api/v1/roles/{id}/permissions/` | replace the role's permissions `{ "permissions": ["<perm-id>"] }` |
| GET | `/api/v1/permissions/` | read-only permission catalogue |
| GET | `/api/v1/permissions/{id}/` | retrieve a permission |

### 9.4 Roles & reusable permission classes

System roles (seeded, `is_system=true`): `customer`, `support_agent`, `team_leader`, `manager`,
`system_admin`. Roles group Django permissions; a role exposes `permission_codes` as
`app_label.codename`.

Reusable DRF permission classes (`apps/rbac/permissions.py`):

| Class | Meaning |
|---|---|
| `HasRole(*codes)` | factory — user holds any of the given role codes |
| `RoleRequired` | uses the view's `required_roles` list |
| `HasPermissionCode` | uses the view's `required_permission` (`app_label.codename`) |
| `IsSystemAdmin` | System Administrator (or superuser) |
| `IsManagerOrAdmin` | Manager or System Administrator |
| `IsTeamLeaderOrAbove` | Team Leader / Manager / System Administrator |
| `IsSupportAgentOrAbove` | Support Agent and above |

Superusers bypass role/permission checks; inactive users are always denied.

### 9.5 Security properties

- No password hash or raw token is ever serialised (`password` excluded from every serializer).
- **Log redaction:** `common.logging.SensitiveDataFilter` masks `password`/`token`/`access`/`refresh`/
  `authorization`/`secret` values in log records.
- **Login rate limiting:** scoped throttles on register/login/refresh/password-reset (per above).
- **Token revocation:** password change/reset, deactivation and role changes blacklist all
  outstanding refresh tokens so stale privileges cannot be exercised.
- All unauthenticated requests to protected endpoints → `401`; authenticated-but-unauthorised → `403`.

---

## 10. Phase 5 — Implemented Inquiry Management (v1)

The implemented inquiry (ticket) surface, all **tenant-scoped** (the tenant is resolved from the
authenticated membership — `X-Tenant-Id` / `?tenant=` may only *select* among the caller's own
memberships). Full isolation strategy: [tenant-isolation.md](tenant-isolation.md).

### 10.1 Inquiries (`/api/v1/inquiries/`)

| Method | Path | Role(s) | Success | Notes |
|---|---|---|---|---|
| POST | `/api/v1/inquiries/` | any tenant member (Customer+) | `201` | ticket number + status assigned server-side |
| GET | `/api/v1/inquiries/` | any tenant member | `200` | customers see only their own; staff see all |
| GET | `/api/v1/inquiries/{id}/` | scoped | `200` | foreign tenant / other customer → `404` |
| PATCH | `/api/v1/inquiries/{id}/` | Support Agent+ | `200` | status change validated by the state machine |
| DELETE | `/api/v1/inquiries/{id}/` | Manager / System Admin | `204` | soft delete |
| POST | `/api/v1/inquiries/{id}/resolve/` | Support Agent+ | `200` | → `resolved`, stamps `resolved_at`; body `{ "note"?: str }` |
| POST | `/api/v1/inquiries/{id}/close/` | Support Agent+ | `200` | → `closed`, stamps `closed_at`; body `{ "note"?: str }` |
| GET | `/api/v1/inquiries/{id}/history/` | scoped | `200` | paginated status-history trail |

**List query parameters:** `?search=` (ticket number, subject, description, customer name) ·
`?status=` `?priority=` `?category=` `?department=` `?assigned_agent=` `?customer=` ·
`?ordering=` (`created_at`, `updated_at`, `ticket_number`, `status`, `priority__level`) ·
`?page=` / `?page_size=` (default 25, max 100).

**Create body** — `{ subject, description?, customer?, category?, priority?, department?,
assigned_agent? }`. Every supplied relation is validated to belong to the request tenant; a non-member
`assigned_agent` → `400`.

**Statuses:** `new · open · pending · on_hold · escalated · resolved · closed`. Illegal transitions →
`400` (RFC 7807). Resolving/closing stamps the matching timestamp; reopening clears both.

### 10.2 Configuration (`/api/v1/inquiry-categories/`, `/api/v1/inquiry-priorities/`)

| Method | Path | Role(s) | Notes |
|---|---|---|---|
| GET | `/api/v1/inquiry-categories/` · `/inquiry-priorities/` | any tenant member | |
| POST/PATCH/DELETE | `/api/v1/inquiry-categories/{id}/` · `/inquiry-priorities/{id}/` | Manager / System Admin | `code` normalised to lower-case; duplicate active `code` → `400` |

Priorities carry `level` (higher = more urgent) and `is_default`; setting one default clears the
previous default for the tenant.


