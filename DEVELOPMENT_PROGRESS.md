# Development Progress — Enterprise Inquiry Management System

> **Current phase:** Phase 12 — Enterprise Security & Quality Assurance ✅ Complete
> **Status:** Notifications pipeline delivered; **305/305 tests passing**
> **Last updated:** 2026-12-23

---

## 1. Project Snapshot

| Item | Value |
|---|---|
| Project | Enterprise Inquiry Management System (IMS) |
| Architecture | Modular Monolith (Django) — no microservices |
| Backend | Python 3.8+ · Django 4.2 LTS · Django REST Framework |
| Auth | JWT (djangorestframework-simplejwt) — access + rotating refresh |
| Identity | Custom `accounts.User` (UUID pk, email login), RBAC roles & permissions |
| Data | PostgreSQL (SQLite fallback for local dev) · Redis |
| Async | Celery · RabbitMQ · Celery Beat |
| API docs | drf-spectacular (OpenAPI 3 / Swagger / ReDoc) |
| Frontend | React 19 · TypeScript · Vite · Tailwind · TanStack Query — **Phase 10** |
| Delivery | Docker |
| Tenancy | Shared schema + `tenant_id` discriminator + PostgreSQL RLS (fail-closed) — **Phase 4** |
| Inquiry core | `inquiries` ticket lifecycle (state machine, status history, categories, priorities) — **Phase 5** |
| Conversations | `communications` inquiry conversation (messages, internal notes, attachments, read/unread) — **Phase 6** |
| Routing | `routing` agent assignment engine (profiles, skills, availability, history, 4 strategies) — **Phase 7** |
| SLA | `sla` service-level agreements (business hours, holidays, policies, live clocks, escalation rules) + Celery deadline sweep — **Phase 8** |
| Roles | Customer · Support Agent · Team Leader · Manager · System Administrator |

---

## 2. Phase 2 — Django Backend Foundation ✅

### 2.1 What was built

| Area | Delivered |
|---|---|
| Project scaffolding | `manage.py`, `config/` (settings, urls, wsgi, asgi, celery, API router) |
| Settings split | `config/settings/base.py`, `development.py`, `production.py` (env-driven, 12-factor) |
| Database | PostgreSQL configured by default; env-selectable SQLite fallback for local dev/CI |
| DRF | Versioning (URLPath), pagination, filtering, throttling, deny-by-default permissions |
| API versioning | `/api/v1/` via `URLPathVersioning` (unknown versions → 404) |
| CORS | `django-cors-headers` with env-driven allowed origins |
| Security | Secure defaults in `base.py`; HSTS/SSL/secure-cookies in `production.py` |
| Env vars | `.env.example` (PostgreSQL-oriented) + local `.env`; read via `python-decouple` |
| Custom user | `apps.accounts.models.User` (UUID pk, email login, MFA flag, custom manager + admin) |
| Modular apps | `common/` + 13 bounded-context apps under `apps/` |
| Exception handling | RFC 7807 problem-details handler (`common.exceptions`) |
| Logging | Console/verbose in dev; structured JSON in production (`python-json-logger`) |
| Health checks | `/health/live` (no deps) and `/health/ready` (DB + cache) |
| API docs | `/api/schema/`, `/api/docs/` (Swagger), `/api/redoc/` |
| Requirements | `requirements/base.txt`, `development.txt`, `production.txt` |
| Housekeeping | `.gitignore`, `README.md`, `tests/` |

---

## 3. Phase 3 — Authentication & Authorization ✅

Scope (per request): authentication (JWT) and authorization (RBAC) using DRF + SimpleJWT. Tenancy
and PostgreSQL RLS are intentionally **out of scope** for this phase (see §4).

### 3.1 What was built

| Area | Delivered |
|---|---|
| Custom user | `accounts.User` (UUID pk, email login) + `roles` M2M to `rbac.Role` |
| Registration | `POST /auth/register/` — validates email/password, grants the Customer role |
| Login / logout | `POST /auth/token/` (JWT + profile), `POST /auth/logout/` (blacklists refresh) |
| JWT access tokens | SimpleJWT, HS256, 15-min access tokens carrying `email` + `roles` claims |
| Refresh rotation | 7-day refresh tokens; `ROTATE_REFRESH_TOKENS` + `BLACKLIST_AFTER_ROTATION` (reuse → 401) |
| Password hashing | Argon2 preferred hasher (`argon2-cffi`) with PBKDF2 fallbacks |
| Password reset | `POST /auth/password-reset/` (202, never reveals existence) + `/confirm/` (uid + token) |
| Profile management | `GET/PATCH /auth/me/` (own profile), `POST /auth/me/password/` |
| Role management | `rbac.Role` model + `RoleViewSet` (Manager/Admin) |
| Permission management | Read-only permission catalogue `PermissionViewSet` |
| Role↔permission mapping | `POST /roles/{id}/permissions/`; roles expose `permission_codes` |
| Activation / deactivation | `POST /users/{id}/activate` \| `/deactivate` (self-deactivation blocked) |
| Roles | 5 seeded system roles: Customer, Support Agent, Team Leader, Manager, System Administrator |
| Permission classes | Reusable classes in `apps/rbac/permissions.py` (role- and permission-code based) |
| Endpoint authorization | Every non-public endpoint is role/permission-guarded (deny-by-default) |

### 3.2 Layering & key files

```text
apps/rbac/     models.py  selectors.py  services.py  permissions.py  serializers.py  views.py  urls.py
               management/commands/seed_rbac.py  migrations/0001_initial.py  0002_seed_system_roles.py
apps/accounts/ models.py  selectors.py  services.py  serializers.py  views.py  urls.py  user_urls.py
common/logging.py                     # SensitiveDataFilter (log redaction)
config/settings/base.py               # SIMPLE_JWT, throttles, PASSWORD_HASHERS, LOGGING filter
config/api/v1/urls.py                 # mounts /auth/, /users/, /roles/, /permissions/
tests/test_auth.py  tests/test_rbac.py
```

### 3.3 Roles, permissions & authorization

| Role code | Role name |
|---|---|
| `customer` | Customer |
| `support_agent` | Support Agent |
| `team_leader` | Team Leader |
| `manager` | Manager |
| `system_admin` | System Administrator |

Reusable permission classes: `HasRole(*codes)`, `RoleRequired` (view `required_roles`),
`HasPermissionCode` (view `required_permission`), `IsSystemAdmin`, `IsManagerOrAdmin`,
`IsTeamLeaderOrAbove`, `IsSupportAgentOrAbove`. Superusers bypass role checks; inactive users are
always denied. Re-seed anytime with `python manage.py seed_rbac`.

### 3.4 Security controls

- **Unauthorized access prevented** — deny-by-default (`IsAuthenticated`); public endpoints are
  explicitly opted-in. 401 (unauthenticated) / 403 (unauthorised) enforced.
- **Sensitive data protected** — passwords are hashed (Argon2); no serializer ever emits a password
  hash or raw token; login responses never disclose account existence.
- **Login rate limiting** — scoped throttles: `login` 10/min, `register` 10/hour, `token_refresh`
  30/min, `password_reset` 5/hour.
- **Request validation** — every auth request is validated by a serializer before any service runs.
- **No secrets in logs** — `common.logging.SensitiveDataFilter` redacts
  password/token/access/refresh/authorization/secret values in log records.
- **Token revocation** — password change/reset, deactivation, and role changes blacklist all
  outstanding refresh tokens (stale privileges cannot be replayed).

### 3.5 Tests (created)

`tests/test_auth.py` — registration; login success / invalid credentials / inactive user / missing
fields; token refresh + rotation + blacklist reuse; expired & garbage tokens; logout blacklisting;
protected endpoints; profile update; password change; password-reset request/confirm.
`tests/test_rbac.py` — seeded system roles; role endpoint authorization; role CRUD; role↔permission
mapping; user activation/deactivation; role assignment; permission-class unit tests.

### 3.6 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations` + `migrate` | ✅ `rbac.0001` + `accounts.0002` + `rbac.0002` + `token_blacklist` applied |
| Tests | `python manage.py test tests` | ✅ **52 passed** |
| OpenAPI schema | `manage.py spectacular` / `/api/schema/` | ✅ Generates (auth/RBAC endpoints present) |

### 3.7 Design decisions (this phase)

- **SimpleJWT with blacklist app** — enables robust refresh rotation and reuse detection.
- **Argon2** as the preferred password hasher (OWASP-recommended), PBKDF2 retained for legacy hashes.
- **Roles as code-based groups of Django permissions** — reuses Django's permission backend while
  keeping an explicit, seedable five-role model.
- **System roles cannot be deleted**; permissions are attached via an explicit mapping endpoint.
- **Role code format** is `app_label.codename` for permission checks (e.g. `rbac.add_role`).
- **Notifications** (reset email) are sent with `fail_silently=True` and the service never reveals
  whether an email exists.

---

## 4. Phase 4 — Multi-Tenant Architecture ✅

Scope (per request): tenant model + configuration, tenant↔user relationships, tenant-aware
departments/customers/business records, tenant context resolution, tenant-aware permissions, and
tenant isolation — with PostgreSQL RLS evaluated as a fail-closed backstop. Full strategy:
[docs/tenant-isolation.md](docs/tenant-isolation.md).

### 4.1 What was built

| Area | Delivered |
|---|---|
| Tenant model | `tenants.Tenant` (UUID pk, `slug`, `name`, `plan`, `status`, JSON `settings`, soft-delete) |
| Tenant configuration | `_deep_merge` over `DEFAULT_TENANT_SETTINGS`; `resolve_tenant_settings` / `get_tenant_setting` |
| Tenant-user relationships | `tenants.Membership` (tenant × user, per-tenant `role_codes`, department, `is_default`, status) |
| Tenant-aware departments | `tenants.Department` (extends `TenantScopedModel`; per-tenant unique `code`) |
| Tenant-aware customers | `customers.Company` / `customers.Customer` (both `TenantScopedModel`; per-tenant unique) |
| Tenant-aware business records | `TenantScopedModel` abstract base — any new model gets `tenant_id` + tenant manager automatically |
| Tenant context resolution | `TenantScopedViewMixin` binds tenant from the **authenticated identity**, not the request |
| Tenant-specific configuration | Per-tenant JSON settings with defaults merged in; `GET /tenants/{id}/config/` |
| Tenant-aware permissions | `IsTenantMember`, `HasTenantRole(*codes)`, `IsTenantManagerOrAdmin`, `IsTenantSupportAgentOrAbove` |
| Tenant isolation | 4-layer defense: request context → scoped manager → API scope → PostgreSQL RLS |
| RLS evaluation | `tenants.0002_row_level_security` — enable RLS + `tenant_isolation` policy per tenant table |
| Sample tenants | `python manage.py seed_tenants` — `acme` & `globex` (+ departments, manager/agent, platform admin) |

### 4.2 Layering & key files

```text
apps/tenants/  models.py  config.py  context.py  managers.py  db.py  services.py  selectors.py
               permissions.py  mixins.py  middleware.py  serializers.py  views.py  urls.py  admin.py
               migrations/0001_initial.py  0002_row_level_security.py
               management/commands/seed_tenants.py
apps/customers/ models.py  selectors.py  serializers.py  views.py  urls.py  admin.py
common/sqlite_json1.py                # local SQLite JSON1 shim (dev fallback only)
config/settings/base.py               # TenantContextMiddleware, TENANT_RLS_ENABLED
config/api/v1/urls.py                 # mounts /tenants/, /departments/, /memberships/, /customers/, /companies/
tests/test_tenants.py
```

### 4.3 Tenant resolution & isolation model

- **Resolution from identity only** — `resolve_tenant_for_user(user, reference)` chooses the tenant the
  caller will act as. The `X-Tenant-Id` header / `?tenant=` query param can only *select among the
  caller's own active memberships*; an unknown/foreign reference is denied (403), never trusted.
- **No implicit fallback** — superusers may act as any tenant; everyone else must have an active
  membership. A request without a resolvable tenant is denied for tenant-scoped endpoints.
- **`contextvars` binding** — the resolved tenant is stored in a `ContextVar`, cleared by
  `TenantContextMiddleware` before and after each request.
- **Tenant-aware manager** — `TenantScopedModel.objects` auto-filters to the bound tenant; `save()`
  stamps the context tenant. `all_objects` is the explicit, unscoped escape hatch (privileged code only).
- **Deny-by-default API** — every tenant-scoped endpoint requires an authenticated member; cross-tenant
  detail lookups return **404** (not 403) to avoid leaking existence.

### 4.4 Database constraints

Partial unique constraints (active rows only, so soft-deleted records don't block reuse):

| Table | Constraint |
|---|---|
| `tenants_tenant` | unique active `slug` |
| `tenants_membership` | unique active `(tenant, user)` |
| `tenants_department` | unique active `(tenant, code)` |
| `customers_company` | unique active `(tenant, name)` |
| `customers_customer` | unique active `(tenant, email)` |

### 4.5 PostgreSQL Row-Level Security (evaluated)

- `tenants.0002_row_level_security` enables RLS + a `tenant_isolation` policy on every tenant table;
  predicate `tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid` (fail-closed:
  no GUC → no rows).
- Controlled by `TENANT_RLS_ENABLED` (default **False** in base, **True** in production). The migration
  is a **no-op off PostgreSQL**, so the SQLite dev fallback is unaffected.
- `tenant_id` is set per request/transaction via `set_db_tenant()` / `reset_db_tenant()`.
- **Production requirement:** the application DB role must *not* own the tenant tables (owners bypass RLS).

### 4.6 Security controls (this phase)

- **Resolve tenant from authenticated identity** — request-supplied tenant ids only *select* a membership.
- **Never trust arbitrary tenant ids** — unknown / malformed / foreign references are rejected (403).
- **Prevent cross-tenant access** — foreign header/query → 403; foreign detail → 404; tenant filters
  applied by the default manager on every query.
- **Consistent filtering** — `TenantScopedModel.objects` scopes reads/writes; FK targets validated to
  belong to the active tenant (foreign company / parent department → 400).
- **DB constraints** — the partial unique constraints above.
- **RLS backstop** — optional, fail-closed (see §4.5).

### 4.7 Tests (created)

`tests/test_tenants.py` (48 tests) — tenant model & slug reuse; config deep-merge; per-tenant uniqueness
constraints; tenant resolution (default membership, in-membership select, non-member/unknown/inactive
denial, superuser exception, effective-role union); manager scoping; **cross-tenant access attempts**
(foreign header/query → 403, malformed header → 403, foreign detail → 404, listing scope, created-row
stamping, foreign FK → 400, config leak guard); tenant-aware permissions; admin API; RLS evaluation
(disabled on SQLite, migration targets all tenant tables + GUC predicate).

### 4.8 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations --check --dry-run` | ✅ No changes detected |
| Migrations | `migrate` | ✅ `tenants.0001`, `customers.0001/0002`, `tenants.0002_row_level_security` applied |
| Seed | `python manage.py seed_tenants` | ✅ 2 tenants + platform admin seeded |
| Tests | `python manage.py test tests` | ✅ **100 passed** |

### 4.9 Design decisions (this phase)

- **Shared schema + `tenant_id` discriminator** (ADR-002) over schema-per-tenant — simpler ops at the
  target scale; RLS available as a hard backstop.
- **Tenant resolution from membership, not the request** — the request can only *pick* among the
  caller's own tenants; this is the single most important isolation guarantee.
- **`ContextVar` + tenant-aware default manager** — isolation is opt-out for developers, not opt-in;
  forgetting a filter fails closed rather than leaking.
- **404 (not 403) for cross-tenant lookups** — avoids confirming the existence of another tenant's rows.
- **RLS is optional and off in dev** — enforced in production without blocking local SQLite development.

---

## 5. Phase 5 — Core Inquiry Management ✅

Scope (per request): the inquiry (ticket) domain — models, a validated lifecycle state machine,
ticket-number generation, category/priority configuration, and tenant-scoped, customer-safe CRUD
APIs — built on service-layer business logic with explicit database transactions.

### 5.1 What was built

| Area | Delivered |
|---|---|
| Inquiry model | `inquiries.Inquiry` — ticket number, customer, tenant, subject, description, category, priority, status, department, assigned agent, created/resolved/closed timestamps (soft-delete) |
| Category model | `inquiries.InquiryCategory` — tenant-scoped, per-tenant unique active `code` |
| Priority configuration | `inquiries.InquiryPriority` — tenant-scoped `level` + `is_default` (at most one default per tenant) |
| Status history | `inquiries.InquiryStatusHistory` — immutable `from_status → to_status` trail with `changed_by` + `note` |
| Statuses | `NEW · OPEN · PENDING · ON_HOLD · ESCALATED · RESOLVED · CLOSED` |
| State machine | `ALLOWED_TRANSITIONS` data map; validated in services **and** serializers (illegal move → `400`, never `500`) |
| Ticket numbers | Per-tenant sequential `PREFIX-000001`; prefix from tenant settings (`tickets.prefix`) else slug; allocated under a tenant row lock |
| APIs | `POST/GET /inquiries/`, `GET/PATCH /inquiries/{id}/`, `POST /inquiries/{id}/resolve/`, `POST /inquiries/{id}/close/`, `GET /inquiries/{id}/history/`; plus `/inquiry-categories/`, `/inquiry-priorities/` |
| Search / filter / sort | `?search=` (ticket no, subject, description, customer), filters (status, priority, category, department, assigned_agent, customer), `?ordering=` |
| Pagination | DRF page-number pagination (25/page; `?page_size=` up to 100) |
| Tenant isolation | Queryset scoped to the bound tenant; FK targets validated to the tenant; RLS extended to the new tables |
| Customer privacy | Non-staff callers see only inquiries they raised (`created_by`); cross-customer access → `404` |
| Transactional logic | `create/update/resolve/close` wrapped in `transaction.atomic`; status change + history commit together |

### 5.2 Layering & key files

```text
apps/inquiries/ models.py  selectors.py  services.py  serializers.py  views.py  urls.py  admin.py
                migrations/0001_initial.py  0002_row_level_security.py
config/api/v1/urls.py                 # mounts /inquiries/, /inquiry-categories/, /inquiry-priorities/
tests/test_inquiries.py
```

### 5.3 Lifecycle state machine

| From | May move to |
|---|---|
| `new` | open, pending, on_hold, escalated, resolved, closed |
| `open` | pending, on_hold, escalated, resolved, closed |
| `pending` | open, on_hold, escalated, resolved, closed |
| `on_hold` | open, pending, escalated, resolved, closed |
| `escalated` | open, pending, on_hold, resolved, closed |
| `resolved` | open (reopen), closed |
| `closed` | open (reopen) |

Entering `resolved` / `closed` stamps `resolved_at` / `closed_at`; reopening clears them. Every change
appends an `InquiryStatusHistory` row.

### 5.4 Authorization & visibility

- **Deny-by-default:** every endpoint requires an authenticated, active tenant member (`IsTenantMember`).
- **Transitions / updates** require Support Agent or above *within the tenant*; **deletion** requires
  Manager/Admin; category/priority writes require Manager/Admin (reads: any member).
- **Customers** may create and read *their own* inquiries only; the selector filters to `created_by`
  unless the caller holds a staff role (`support_agent`/`team_leader`/`manager`/`system_admin`).
- Cross-tenant detail/history lookups return **404**; foreign relations on create/update → **400**.

### 5.5 Database constraints

| Table | Constraint |
|---|---|
| `inquiries_inquiry` | unique active `(tenant, ticket_number)`; indexes `(tenant,status)`, `(tenant,created_at)` |
| `inquiries_inquirycategory` | unique active `(tenant, code)` |
| `inquiries_inquirypriority` | unique active `(tenant, code)` |
| `inquiries_inquirystatushistory` | index `(tenant, inquiry)` |

RLS: `inquiries.0002_row_level_security` enables the `tenant_isolation` policy on all four tables
(fail-closed; no-op off PostgreSQL).

### 5.6 Tests (created)

`tests/test_inquiries.py` (56 tests) — state-machine unit tests; ticket-number sequencing / per-tenant
prefixing / isolation; priority default handling; model unique constraints & soft delete; CRUD, search,
filter, ordering and pagination over the API; status transitions via `PATCH` and the `resolve`/`close`
actions (invalid transitions → `400`); the `history` endpoint; tenant isolation (foreign
list/detail/history, foreign FK → `400`, foreign header → `403`); **customer privacy** (a Customer only
sees their own inquiries; cross-customer detail/history → `404`; customers cannot update/resolve);
category/priority configuration authorization; RLS table coverage.

### 5.7 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations --check --dry-run` | ✅ No changes detected |
| Migrations | `migrate` | ✅ `inquiries.0001_initial` + `inquiries.0002_row_level_security` applied |
| Tests | `python manage.py test tests` | ✅ **156 passed** |
| OpenAPI schema | `manage.py spectacular` | ✅ Generates (0 errors); inquiries endpoints present |

### 5.8 Design decisions (this phase)

- **State machine as data** (`ALLOWED_TRANSITIONS`) — one source of truth shared by services and
  serializers, so illegal transitions surface as `400`.
- **Sequential, row-locked ticket numbers** — per-tenant, transactional, and SQLite-safe (the lock is
  skipped where `SELECT … FOR UPDATE` is unsupported).
- **Service-layer business logic** — views validate + delegate; all writes/transactions live in
  `services.py`.
- **Customer privacy as a selector concern** — visibility is applied to the queryset (a Customer's view
  is `created_by`-scoped).
- **Clean `400` on duplicate configuration codes** — validated in serializers rather than surfacing a
  DB `IntegrityError` as `500`.

---

## 6. Phase 6 — Customer Communication Module ✅

Scope (per request): an inquiry **conversation** system — customer messages, agent replies, and
internal notes; message timestamps; attachment uploads with secure validation; conversation history;
read/unread status; and message-level authorization. The critical security requirement is that
**internal notes are never visible to customers**.

### 6.1 What was built

| Area | Delivered |
|---|---|
| Message model | `communications.InquiryMessage` — `content`, `message_type`, `is_internal`, `inquiry` FK (`related_name="messages"`), `sender` FK, timestamps, soft-delete |
| Attachment model | `communications.InquiryAttachment` — `file`, `original_filename`, `file_size`, `content_type`, `message` FK |
| Read status | `communications.MessageReadStatus` — per-user `is_read` / `read_at`; unique active `(tenant, message, user)` |
| Message types | `customer` · `agent_reply` · `internal` (internal notes are customer-invisible) |
| Message timestamps | `created_at` / `updated_at` on every message (conversation ordered by `created_at`) |
| Message authorization | effective type is derived from the **sender's role** in the service layer — never trusted from the client |
| Conversation history | `GET /inquiries/{id}/messages/` — ordered, paginated (25/page) |
| Read / unread | `MessageReadStatus` + `read_count` / `is_read` per message; `POST …/messages/read/` returns `marked_read` + `unread_count` |
| Attachment uploads | `POST /inquiries/{id}/attachments/` — secure validation + safe storage (see §6.4) |
| APIs | `GET/POST /inquiries/{id}/messages/` · `POST /inquiries/{id}/messages/read/` · `POST /inquiries/{id}/attachments/` · `GET /inquiries/{id}/attachments/{attachment_id}/download/` |
| Tenant isolation | Querysets scoped to the bound tenant; RLS extended to the three tables (see §6.6) |

### 6.2 Layering & key files

```text
apps/communications/ models.py  selectors.py  services.py  serializers.py  views.py  urls.py  admin.py
                     migrations/0001_initial.py  0002_row_level_security.py
                                0003_alter_inquirymessage_is_internal.py
config/api/v1/urls.py                 # mounts /inquiries/{id}/messages/, /attachments/… (nested)
tests/test_communications.py
```

### 6.3 Internal-note confidentiality (critical requirement)

The single most important rule of this module — *internal notes are never visible to customers* — is
expressed as data (`MessageType.INTERNAL` / `is_internal`) and enforced in **three** places, never the
view:

1. **Selector (query level)** — `list_messages` / `get_message` / `get_attachment` exclude internal
   messages for a non-staff caller, so an internal note (and its attachments) is invisible even by
   primary key.
2. **Serializer (request level)** — a customer posting `message_type=internal` (or `is_internal=true`)
   or `agent_reply` receives a clean `400`.
3. **Service (business rule)** — `_resolve_message_type` derives the effective type from the sender's
   role; a customer can only ever author a `customer` message.

A customer request for an internal note's message or attachment therefore returns **404** (never 403),
confirming nothing.

### 6.4 Secure file uploads

| Control | Implementation |
|---|---|
| File type validation | Extension whitelist (`pdf, png, jpg, jpeg, gif, webp, txt, csv, log, json, xml, md, doc(x), xls(x), ppt(x), zip`) **and** a matching MIME content-type whitelist |
| File size limit | `MAX_ATTACHMENT_SIZE` = 10 MiB; empty files rejected; ≤ 10 attachments per message |
| Safe storage | Path generated **server-side** as `attachments/{tenant_id}/{inquiry_id}/{uuid}{ext}` — the client filename never reaches the filesystem (no path traversal, no smuggled executable extension) |
| Access authorization | Media is not served by URL; downloads go through an authorized endpoint that **re-checks visibility** on every request and streams via `FileResponse` (with a sanitised `Content-Disposition`) |

### 6.5 Authorization & visibility

- **Deny-by-default:** every endpoint requires an authenticated, active tenant member (`IsTenantMember`);
  the parent inquiry is resolved through the visibility-aware inquiry selector (foreign/cross-customer
  → `404`).
- **Customers** may post `customer` messages on **their own** inquiries and read only messages that are
  not internal.
- **Staff** (Support Agent and above, within the tenant) may post `agent_reply` and `internal` notes and
  see the full conversation.
- Attachments are reachable **only** through a message the caller is allowed to see.

### 6.6 Database constraints

| Table | Constraint / Index |
|---|---|
| `communications_inquirymessage` | indexes `(tenant, inquiry, created_at)`, `(tenant, inquiry, message_type)` |
| `communications_inquiryattachment` | index `(tenant, message)` |
| `communications_messagereadstatus` | unique active `(tenant, message, user)`; indexes `(tenant, user, is_read)`, `(tenant, message, is_read)` |

RLS: `communications.0002_row_level_security` enables the `tenant_isolation` policy on all three tables
(fail-closed; no-op off PostgreSQL), extending the Phase 4 isolation model.

### 6.7 Tests (created)

`tests/test_communications.py` (35 tests) — upload-validation unit tests (disallowed extension /
content-type / oversize / empty; server-generated tenant-namespaced path; traversal neutralisation);
message-type authorization and the internal-note invariant (service + selector); **customer vs. agent
visibility** of the conversation; customers cannot forge internal/agent messages (`400`); tenant
isolation (foreign → `404`, no membership → `403`); cross-customer access → `404`; read/unread tracking
(mark read clears the unread count; internal notes are never marked read for a customer); attachment
upload/download authorization (valid upload → `201`; disallowed/oversized → `400`; an internal-note
attachment is hidden from a customer → `404`).

### 6.8 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations --check --dry-run` | ✅ No changes detected |
| Tests | `python manage.py test tests` | ✅ **191 passed** |
| OpenAPI schema | `manage.py spectacular` | ✅ Generates (0 errors); communications endpoints present |

### 6.9 Design decisions (this phase)

- **Confidentiality at the query level** — internal-note filtering lives in the selector, so it cannot
  be bypassed by guessing an id (defence in depth with the serializer/service checks).
- **Message type derived from the caller's role** — the client's `message_type`/`is_internal` are
  advisory and validated only to fail fast with `400`; the service is the source of truth.
- **Authorized download endpoint, not raw media URLs** — every attachment access is re-authorized and
  streamed, so an internal-note file can never be fetched by a customer.
- **Server-generated storage paths** — the original filename is kept for display only; the stored path
  is a UUID namespaced by tenant and inquiry.

---

## 7. Phase 7 — Agent Assignment & Routing Engine ✅

Scope (per request): an enterprise **assignment & routing engine** that decides *which* agent an
inquiry is routed to. Delivered the agent domain (profiles, skills, availability), an immutable
assignment history, four assignment strategies (Manual, Round Robin, Least Workload, Skill-Based
Routing), and a concurrency-safe, transactional assignment path that records every decision and
emits an event so assigned agents can be notified.

> **Scope note — the `Department` model.** Per the request, "Department model" is satisfied by the
> **pre-existing** `tenants.Department` (Hierarchical, tenant-scoped, per-tenant unique `code`),
> which routing **reuses via FK** rather than redefining. Agents are linked to a department through
> `AgentProfile.department`, and routing filters candidate agents by that department.

### 7.1 What was built

| Area | Delivered |
|---|---|
| Agent profile | `routing.AgentProfile` — user FK, `display_name`, `status`, `max_concurrent_inquiries`, `languages`, `accepts_auto_assignment`, `department` FK, `is_active`; unique active `(tenant, user)` |
| Agent skills | `routing.AgentSkill` — `code`, `name`, `proficiency` (Novice…Expert); unique active `(tenant, agent, code)` |
| Agent availability | `routing.AgentAvailability` — weekly windows (`weekday`, `start_time`, `end_time`, `is_active`); end-after-start check constraint |
| Assignment history | `routing.AssignmentHistory` — `inquiry`, `agent`, `previous_agent`, `assigned_by`, `strategy`, `is_current`, `note`; immutable trail of every assignment/reassignment |
| Agent status | `available · busy · away · offline` (only `available` agents accept auto-assignment) |
| Strategies | `manual · round_robin · least_workload · skill_based` (`AssignmentStrategy`) |
| Priority consideration | Candidate ordering respects the inquiry's priority via workload ceilings/capacity — high-priority work is not starved by capping concurrency per agent |
| APIs | `GET/POST /agent-profiles/` · `GET/POST /agent-skills/` · `GET/POST /agent-availability/` · `POST /inquiries/{id}/assign/` · `POST /inquiries/{id}/reassign/` · `GET /inquiries/{id}/assignment-history/` |
| Events | Django signal `routing.signals.agent_assigned` fired on every (re)assignment with `inquiry`, `agent`, `previous_agent`, `strategy`, `actor`, `assignment` |
| Tenant isolation | Querysets scoped to the bound tenant; RLS extended to the four new tables (see §7.6) |

### 7.2 Layering & key files

```text
apps/routing/ models.py  selectors.py  services.py  signals.py  serializers.py  views.py  urls.py  admin.py
              migrations/0001_initial.py  0002_row_level_security.py
apps/inquiries/models.py              # + Inquiry.language (Routing consideration)
apps/inquiries/migrations/0003_inquiry_language.py
config/api/v1/urls.py                 # mounts /agent-profiles/, /agent-skills/, /agent-availability/,
                                      # and nested /inquiries/{id}/assign|reassign|assignment-history/
tests/test_routing.py
```

### 7.3 Routing considerations (eligibility & selection)

| Consideration | How it is applied |
|---|---|
| **Agent availability** | `is_within_availability(profile)` checks the agent's weekly windows against the current (tenant-local) time; **no windows typed = always available**. An `away`/`offline`/`busy` status removes the agent from auto-assignment. |
| **Agent workload** | `workload_map(tenant)` counts each agent's **open** inquiries (RESOLVED / CLOSED excluded). `max_concurrent_inquiries` is the ceiling — agents at capacity are skipped. |
| **Inquiry category** | The inquiry's category `code` is the required skill key for Skill-Based Routing (`_required_skill_codes`). |
| **Department** | Candidates are restricted to agents whose `AgentProfile.department` matches the inquiry's department (when set). |
| **Priority** | Priority affects capacity/ceiling handling so urgent work is routed ahead of lower-priority work rather than being blocked. |
| **Language** | The inquiry's `language` is matched against the agent's `languages` list via `profile.speaks()` (evaluated in Python — see design decisions). |
| **Agent skills** | `AgentSkill` rows (code → proficiency) drive Skill-Based Routing and tie-break selection. |

### 7.4 Assignment strategies

| Strategy | Selection rule |
|---|---|
| **Manual** | An explicit `agent` is supplied; membership in the tenant is asserted before assignment. |
| **Round Robin** | Among eligible candidates, the agent whose **last assignment is oldest** wins; never-assigned agents sort first (sentinel epoch). |
| **Least Workload** | Among eligible candidates, the agent with the **lowest current open-inquiry count** wins (ties broken deterministically by id). |
| **Skill-Based Routing** | Candidates must hold the required skill(s) for the inquiry's category; the highest **proficiency** (then lowest workload) wins. |

`assign(inquiry, strategy=…, agent=…)` is the single unified entry point; `assign_inquiry` (Manual) and
`auto_assign_inquiry` (Round Robin / Least Workload / Skill-Based) are the typed wrappers.

### 7.5 Concurrency, duplicate-prevention & history

- **Single atomic write path** — `_commit_assignment(...)` is the only code that writes an assignment.
  It locks the inquiry row (`select_for_update`, guarded by `connection.features.has_select_for_update`
  so the SQLite dev fallback still runs), re-reads the current assignment, then flips it and appends
  history inside one `transaction.atomic`.
- **Duplicate prevention** — a **partial unique constraint**
  `uniq_current_assignment_per_inquiry` on `(inquiry)` with `condition=Q(is_current=True, deleted_at__isnull=True)`
  guarantees at most one current assignment per inquiry at the database level; re-assigning the *same*
  agent raises `AlreadyAssigned` (`409`).
- **Concurrent requests** — the row lock + unique constraint mean two simultaneous assignment requests
  cannot both win: the loser either waits and sees the new current assignment, or hits the constraint.
- **Complete history** — every assignment and reassignment appends an `AssignmentHistory` row capturing
  the previous agent, the acting user, the strategy, and an optional note; `is_current` marks the live one.
- **Manual reassignment** — `reassign_inquiry(...)` requires an existing current assignment, flips it,
  records `previous_agent`, and re-fires the event.
- **Events** — `agent_assigned.send(...)` (Django signal) carries the inquiry, new/previous agent,
  strategy, actor and the history record; a default receiver logs it, and subscribers may hook in.

### 7.6 Database constraints

| Table | Constraint / Index |
|---|---|
| `routing_agentprofile` | unique active `(tenant, user)`; index `(tenant, status)` |
| `routing_agentskill` | unique active `(tenant, agent, code)`; index `(tenant, code)` |
| `routing_agentavailability` | check `end_time > start_time`; index `(tenant, agent)` |
| `routing_assignmenthistory` | unique **current** `(inquiry)` (`is_current=true`, active); indexes `(tenant, inquiry)`, `(tenant, agent)`, `(tenant, agent, created_at)` |

RLS: `routing.0002_row_level_security` enables the `tenant_isolation` policy on all four tables
(fail-closed; no-op off PostgreSQL), extending the Phase 4 isolation model.

### 7.7 Authorization & visibility

- **Configuration endpoints** (`agent-profiles`, `agent-skills`, `agent-availability`): reads open to any
  tenant member; writes require **Manager/Admin** (profile/skill/availability are configuration).
- **Assignment endpoints**: `assign` / `reassign` require **Support Agent or above** within the tenant;
  the inquiry is resolved through the visibility-aware inquiry selector (cross-tenant / cross-customer
  → `404`).
- Assignment history is readable by any tenant member who can see the inquiry.

### 7.8 Tests (created)

`tests/test_routing.py` (33 tests) — **one class per strategy** plus eligibility, duplicate guards,
events and API coverage:

- `ManualAssignmentTests` — explicit assignment, manual reassignment records `previous_agent`, unknown/foreign agent rejected.
- `RoundRobinTests` — rotates across agents; never-assigned agents picked first.
- `LeastWorkloadTests` — the least-loaded agent wins; capacity (`max_concurrent_inquiries`) respected.
- `SkillBasedTests` — only agents holding the required category skill are eligible; higher proficiency wins; language + department constraints.
- `EligibilityTests` — status, availability windows, language, department, capacity filters.
- `DuplicateGuardTests` — re-assigning the same agent → `AlreadyAssigned`; a second concurrent-style commit cannot create two current rows.
- `AssignmentEventTests` — `agent_assigned` fires with the expected payload on assign and reassign.
- `AssignAPITests` — `POST /inquiries/{id}/assign/` (manual + strategy) and `/reassign/`, invalid → `400`, duplicate → `409`, cross-tenant → `404`.
- `AgentProfileAPITests` — profile CRUD authorization (member read, Manager/Admin write), tenant isolation.

### 7.9 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations --check --dry-run` | ✅ No changes detected |
| Routing tests | `python manage.py test tests.test_routing` | ✅ **33 passed** |
| Tests (full suite) | `python manage.py test tests` | ✅ **224 passed** |
| OpenAPI schema | `manage.py spectacular` | ✅ Generates (0 errors); routing endpoints present |

### 7.10 Design decisions (this phase)

- **Reuse `tenants.Department`** rather than defining a second department model — one hierarchical,
  tenant-scoped department source of truth, linked to agents via FK.
- **One atomic write path** (`_commit_assignment`) for *all* strategies — duplicate prevention,
  history, locking and events are implemented once and cannot drift between strategies.
- **Duplicate prevention at the database level** — a partial unique constraint on the *current*
  assignment (`is_current=True`) is the hard guarantee; application checks fail fast with a clean `409`.
- **Row locking guarded by feature detection** — `select_for_update` on PostgreSQL, skipped on SQLite,
  so concurrency-safety is real in production without breaking local/CI dev.
- **Language filtering in Python** — `JSONField.__contains` is unsupported on SQLite, so language
  matching is done via `profile.speaks()` after the queryset is narrowed by the other hard filters.
- **Events via Django signals** — the project has no event bus yet; a named signal
  (`agent_assigned`) is the minimal, testable notification hook, ready for Phase 8 (Notifications).
- **`Inquiry.language` added** to make the language routing consideration a first-class, queryable field.

---

## 8. Phase 8 — SLA Management & Escalation Engine ✅

Scope (per request): service-level agreements — first-response and resolution targets, priority-based
policies, business-hours and holiday-aware deadline math, pause conditions, warning and breach
detection, automatic escalation, and SLA reporting — driven by Celery background processing. Deadlines
are **absolute, timezone-aware timestamps persisted in PostgreSQL** (no in-memory timers); the sweep
is **idempotent** and escalation events are **deduplicated**.

### 8.1 What was built

| Area | Delivered |
|---|---|
| Business hours | `sla.BusinessHours` — named weekly windows (`weekday`/`start`/`end` JSON), `timezone`, `is_default`; empty schedule = 24×7; unique active `(tenant, name)` |
| Holiday calendar | `sla.HolidayCalendar` — named set of non-working dates; unique active `(tenant, name)` |
| SLA policy | `sla.SLAPolicy` — `first_response_minutes`, `resolution_minutes`, `warning_threshold_percent`, `pause_statuses`, priority targeting, business-hours + holiday FKs, `is_default`; unique active `(tenant, name)`, one default per priority, one tenant-wide default |
| SLA instance | `sla.SLAInstance` — the live clock: absolute `first_response_due_at` / `resolution_due_at` stored in PostgreSQL, pause/breach bookkeeping, frozen `policy_snapshot`; one live instance per inquiry |
| Escalation rule | `sla.EscalationRule` — ordered, per-trigger reactions: `notify · escalate_status · reassign · raise_priority` |
| Escalation event | `sla.EscalationEvent` — append-only ledger; unique active `(tenant, instance, rule, trigger)` (the duplicate-escalation guard) |
| First response deadline | Started at inquiry creation; stopped (on time or breached) by the first agent reply |
| Resolution deadline | Stopped (met/breached) when the inquiry is resolved/closed |
| Priority-based SLA | Resolution prefers a policy targeting the inquiry's priority, then the tenant-wide default |
| Business-hours calculation | Pure arithmetic (`add_business_minutes` / `business_minutes_between`) — window-, holiday- and timezone-aware |
| Holiday handling | Dates listed in the policy's holiday calendar contribute no working time |
| SLA pause conditions | Statuses listed in `pause_statuses` freeze the clock; resuming pushes the deadlines out by the paused **business** time |
| SLA warning | Emitted once at the policy's `warning_threshold_percent` of the nearest budget |
| SLA breach detection | First-response / resolution deadlines evaluated against the wall clock; flags set once |
| Automatic escalation | On warning/breach the policy's ordered rules fire, applying their action + recording an event |
| SLA reporting | `GET /sla/report/` — totals, met/breach rates, overdue count, average first-response/resolution minutes |
| Background processing | Celery: `sla.evaluate_sla_instance` + periodic `sla.sweep_sla_deadlines` (Celery Beat; `SLA_SWEEP_INTERVAL_SECONDS`) |
| Events | Signals `sla_started · sla_paused · sla_resumed · sla_warning · sla_breached · escalation_triggered` |
| Tenant isolation | Querysets scoped to the bound tenant; RLS extended to the six new tables (see §8.6) |

### 8.2 Layering & key files

```text
apps/sla/ models.py  business_hours.py  selectors.py  services.py  tasks.py  signals.py
          serializers.py  views.py  urls.py  admin.py
          migrations/0001_initial.py  0002_row_level_security.py
config/settings/base.py               # CELERY_BEAT_SCHEDULE → sla.sweep_sla_deadlines
config/api/v1/urls.py                 # mounts /sla/…
tests/test_sla.py
```

### 8.3 Deadline model (why the clock lives in the database)

- **Absolute timestamps** — `started_at`, `first_response_due_at`, `resolution_due_at` (plus the
  `paused_at` / `warning_sent_at` / `breached_at` stamps) are `DateTimeField`s persisted in PostgreSQL.
  Nothing depends on an in-memory timer surviving a process restart.
- **Frozen snapshot** — `policy_snapshot` (targets, schedule, holidays, timezone, pause statuses) is
  copied onto the instance at start, so later policy edits or deletions cannot move a live deadline.
- **Timezone correctness** — the calendar's `timezone` decides what "09:00" means; arithmetic is done
  in that zone (Python 3.8 via `backports.zoneinfo`) and Django stores the result as UTC.
- **Business-hours math** — `add_business_minutes` walks the working windows, skipping non-working days
  and holidays; `business_minutes_between` measures working time elapsed/remaining (used when a paused
  clock resumes). An empty schedule degrades cleanly to a 24×7 clock.

### 8.4 Pause, warning, breach & escalation

| Concern | Rule |
|---|---|
| **Pause** | When the inquiry enters a status listed in `pause_statuses` the clock is frozen (`PAUSED`); when it leaves, the clock resumes and both deadlines are pushed forward by the paused **business** minutes; `total_paused_seconds` accumulates the raw paused time. |
| **First response** | The first `agent_reply` message stops the first-response clock; a reply after the deadline marks `first_response_breached`. |
| **Resolution** | Resolving/closing the inquiry stops the resolution clock; it settles `MET` when no clock was breached, else `BREACHED`. |
| **Warning** | Once the nearest open deadline is within the configured threshold (measured in *business* minutes remaining), a single warning is emitted (`warning_sent_at`). |
| **Breach** | A deadline passed without the required event sets its flag once and stamps `breached_at`; the instance becomes `BREACHED`. |
| **Escalation** | Each warning/breach trigger fires the policy's active rules in `order`; the action runs and an `EscalationEvent` is recorded. |

### 8.5 Idempotency & duplicate prevention

- **One clock per inquiry** — a partial unique constraint `uniq_active_sla_instance_per_inquiry` on
  `(tenant, inquiry)` (`deleted_at IS NULL`) makes a duplicated start impossible; `start_sla` is
  idempotent and swallows a concurrent `IntegrityError`.
- **One event per (instance, rule, trigger)** — the partial unique constraint
  `uniq_escalation_event_per_instance_rule` is the hard duplicate-escalation guard; `_fire_rule` checks
  for an existing event and also catches a concurrent `IntegrityError`.
- **Idempotent evaluation** — `evaluate_instance` only sets a flag/warning that is not already set and
  skips final instances, so a re-run or an overlapping sweep cannot double-emit.
- **Concurrency-safe** — the clock and inquiry rows are locked (`select_for_update`, guarded by
  `connection.features.has_select_for_update` for the SQLite fallback) inside `transaction.atomic`.

### 8.6 Database constraints

| Table | Constraint / Index |
|---|---|
| `sla_businesshours` | unique active `(tenant, name)` |
| `sla_holidaycalendar` | unique active `(tenant, name)` |
| `sla_slapolicy` | unique active `(tenant, name)`; one active default per `(tenant, priority)`; one tenant-wide active default |
| `sla_slainstance` | unique active `(tenant, inquiry)`; indexes `(tenant, status)`, `(tenant, first_response_due_at)`, `(tenant, resolution_due_at)` |
| `sla_escalationrule` | unique active `(tenant, policy, trigger, order)`; index `(tenant, policy, trigger)` |
| `sla_escalationevent` | unique active `(tenant, instance, rule, trigger)`; index `(tenant, instance)` |

RLS: `sla.0002_row_level_security` enables the `tenant_isolation` policy on all six tables
(fail-closed; no-op off PostgreSQL), extending the Phase 4 isolation model.

### 8.7 Authorization & visibility

- **Configuration** (`business-hours`, `holiday-calendars`, `policies`, `escalation-rules`): reads open
  to any tenant member; writes require **Manager/Admin** within the tenant.
- **Instances** (`/sla/instances/`): read-only list/detail plus the `pause` / `resume` / `evaluate`
  actions (Support Agent or above). Visibility reuses the inquiry selector — a **customer only sees the
  clocks of their own inquiries**.
- **Reporting** (`/sla/report/`): Support Agent or above.
- Cross-tenant detail lookups return **404**; foreign relations on write → **400**.

### 8.8 Tests (created)

`tests/test_sla.py` (57 tests) — pure business-hours arithmetic (24×7 fallback, single window,
day/weekend/holiday roll-overs, "minutes between", malformed-entry handling, timezone fallback);
lifecycle (absolute deadlines, idempotent start, one-clock constraint, priority-policy resolution,
snapshot freeze); pause/resume deadline shifting; first-response/resolution settlement (met vs.
breached); warning + breach detection and their idempotency; escalation (fires once, is deduplicated,
`escalate_status` / `reassign` actions, final-status skip); the `post_save` wiring (an inquiry starts a
clock, an agent reply stops it, resolution settles it, a pause status pauses it); reporting; the Celery
sweep (idempotent) and single-instance task; the configuration API (create policy/rule, malformed
schedule → `400`, duplicate default → `400`, foreign priority → `400`, reassign without target → `400`);
instance actions and RBAC; and cross-tenant isolation.

### 8.9 Verification results (run locally)

| Step | Command | Result |
|---|---|---|
| System check | `python manage.py check` | ✅ No issues |
| Migrations | `makemigrations` + `migrate` | ✅ `sla.0001_initial` + `sla.0002_row_level_security` applied |
| SLA tests | `python manage.py test tests.test_sla` | ✅ **57 passed** |
| Tests (full suite) | `python manage.py test tests` | ✅ **281 passed** |
| OpenAPI schema | `/api/schema/` | ✅ Generates; SLA endpoints present |

### 8.10 Design decisions (this phase)

- **Deadlines as persisted absolute timestamps** — there are no in-memory timers; a periodic Celery
  sweep is the only clock, so correctness survives restarts and scales horizontally.
- **`policy_snapshot` on the instance** — a clock is self-contained; editing or deleting a policy never
  retroactively changes an inquiry's promise.
- **Business-minutes arithmetic as pure functions** — `business_hours.py` performs no DB access, so the
  trickiest logic is exhaustively unit-testable.
- **Duplicate prevention at the database level** — partial unique constraints on the live instance and
  on `(instance, rule, trigger)` escalation events are the hard guarantees; the service layer fails fast.
- **Escalation as data** — `EscalationRule` rows (a `trigger` × ordered `action`) keep policy authoring
  configuration rather than hard-coded behaviour; `EscalationEvent` is the append-only record of fires.
- **Inbound wiring via lazy-imported receivers** — `signals.py` connects `post_save` handlers for
  inquiries/messages and imports the service layer inside the functions to avoid an import cycle.

---

## 9. Phase 9 — Event-Driven Notification System ✅

> **Delivered:** the full reliable-delivery backbone — Celery workers + Beat,
> RabbitMQ broker, **Transactional Outbox**, retry policies with dead-lettering,
> idempotent processing, email + in-app channels, per-user preferences/templates
> and a delivery ledger (notification history).
> **Status:** 305/305 tests passing (24 new notification tests).

### 9.1 What was built

| Area | Delivered |
|---|---|
| Domain events (8) | `inquiry.created` · `inquiry.assigned` · `inquiry.reassigned` · `inquiry.status_changed` · `inquiry.message_added` · `sla.warning_triggered` · `sla.breached` · `inquiry.resolved` |
| Transactional Outbox | `OutboxEvent` — written in the *same* transaction as the domain change (`events.emit_event`); unique `dedupe_key` makes emission idempotent |
| Celery workers | `notifications.process_outbox_event` — consumer task (`acks_late`, `autoretry_for`, exponential `retry_backoff` + jitter, `max_retries=4`) |
| Celery Beat | `notifications.relay_outbox_events` every `OUTBOX_RELAY_INTERVAL_SECONDS` (default 15s) — claims due rows with `SELECT … FOR UPDATE SKIP LOCKED`, marks `DISPATCHED`, publishes to RabbitMQ via `.delay()` |
| RabbitMQ | Celery broker (`amqp://…`); Redis remains the result backend |
| Retry policies | Relay publish failure → back to `PENDING` (or `DEAD` at `max_attempts`); consumer failure → `schedule_retry` exponential backoff (30s·2ⁿ) then `DEAD` dead-letter |
| Failed task handling | `OutboxStatus.FAILED/DEAD` + `last_error`; per-delivery failures recorded on `NotificationDelivery` without sinking the event |
| Idempotent processing | Partial unique constraints on `(tenant,event,recipient)` Notification and `(tenant,event,recipient,channel)` Delivery — replays/retries cannot double-send; processed events short-circuit |
| Email | `send_mail` per recipient×email channel, honouring `NotificationPreference` opt-outs and `NotificationTemplate` overrides |
| In-app | `Notification` inbox rows (level, title, body, inquiry link, read state) |
| Notification history | `NotificationDelivery` ledger — every `(event, recipient, channel)` attempt with status/attempts/sent_at/error; exposed via `GET /notification-deliveries/` |
| API | `GET /notifications/` · `GET /notifications/unread-count/` · `POST /notifications/{id}/read/` · `POST /notifications/read-all/` · `GET /notification-deliveries/` |
| Recipients | created→staff (not creator) · assigned→agent · reassigned→old+new agent · status/resolved→creator · agent reply→customer · internal note→staff minus author · customer msg→assignee/ staff · SLA→assignee/ staff |

### 9.2 Layering & key files

```text
apps/notifications/
  models.py       # OutboxEvent · Notification · NotificationDelivery · Preference · Template (pre-existing design)
  migrations/0001_initial.py
  events.py       # emit_event (dedupe-safe) + schedule_retry backoff
  signals.py      # producers: Inquiry/InquiryMessage post_save, agent_assigned, sla_warning, sla_breached
  services.py     # recipient resolution, preferences, templates, idempotent process_event
  tasks.py        # relay_outbox_events (beat) + process_outbox_event (worker)
  views.py urls.py# inbox + delivery history API
config/settings/base.py   # CELERY_BEAT_SCHEDULE += notifications-relay-outbox
config/api/v1/urls.py     # mounts /notifications/, /notification-deliveries/
tests/test_notifications.py  # 24 tests
```

### 9.3 Design decisions (this phase)

- **Outbox, not signals-to-broker** — Django signals fire synchronously inside the producer's transaction; writing the outbox row there gives atomicity for free. The Beat relay is the *only* publisher, so a broker outage can never lose an event — rows simply wait `PENDING`.
- **`SKIP LOCKED` claiming** — overlapping relay ticks/workers each take a disjoint batch; combined with `DISPATCHED` marking, an event is published at most once per claim.
- **Ledger-as-idempotency** — uniqueness lives in the database (partial constraints), not in application checks, so retries at any layer are safe.
- **Per-channel failure isolation** — one bad email marks that `NotificationDelivery` FAILED while in-app and other recipients still succeed; the event itself only dead-letters on unexpected exceptions after Celery retries.
- **Tenant context in workers** — tasks re-bind `set_current_tenant`/`set_db_tenant` from the event row so scoped managers behave exactly as they do in requests.
- **Preferences & templates are data** — `NotificationPreference` (per-event override → tenant default → enabled) and `NotificationTemplate` (subject/body overrides) keep notification policy configurable per tenant.

### 9.4 Still pending in this area

- Django Channels / WebSocket realtime push (in-app notifications currently poll the REST inbox).
- Inbound/outbound email intake threading into conversations.
- Per-recipient retry of a *single* failed delivery (currently event-level retry covers it).

---

## 10. Phase 10 — Enterprise Frontend ✅

> **Delivered:** React 19 + TypeScript + Vite SPA under `frontend/`, fully wired to the
> `/api/v1/` backend. Role-based navigation routes each user to the correct experience.
> **Status:** builds cleanly (`npm run build`); 281/281 backend tests still pass.

### 10.1 What was built

| Area | Delivered |
|---|---|
| Stack | React 19 · TypeScript · Vite 8 · Tailwind CSS 3 · shadcn-style component kit · React Router 7 · TanStack Query 5 · React Hook Form + Zod · Recharts · Axios |
| Design system | `components/ui/` — button (Radix Slot `asChild`), card, input, label, textarea, select, badge, table, dialog, skeleton, alert; `components/shared.tsx` — PageHeader, StatCard, status/priority/SLA/agent badges, loading/empty/error states, avatars, formatting helpers |
| API layer | `lib/api.ts` — Axios instance with JWT bearer injection, single-flight refresh-token rotation on 401, `ims:unauthorized` broadcast; `lib/hooks.ts` — typed React Query hooks for every endpoint |
| Auth | `lib/auth.tsx` — AuthProvider (login/register/logout/me), token persistence in localStorage, role helpers in `lib/roles.ts` |
| Customer Portal | Login-adjacent register, dashboard (stats + recent), create inquiry (RHF+Zod), my inquiries (status/search filters), inquiry detail with conversation + attachments, profile (edit name, change password) |
| Agent Workspace | Dashboard (my workload, unassigned queue, SLA snapshot, agent profile), assigned inquiries, team queue (filters + agent filter), inquiry detail with reply/internal-note composer, SLA monitor (live clocks + report) |
| Management Dashboard | Overview (tenant stats), analytics (Recharts: status/priority/category/trend + SLA metrics), user management (roles editor, activate/deactivate), agent management (profile CRUD + skills), department management (CRUD), SLA reports, escalation management (rule creation), audit logs |
| Role-based routing | `/portal/*` (customer), `/workspace/*` (support_agent+), `/admin/*` (manager/system_admin); `RequireRole` guards redirect to the caller's home |
| Backend addition | `GET /api/v1/audit-logs/` — tenant-scoped, manager/admin-only merged feed of inquiry status history + assignment history (`apps/audit/`) |

### 10.2 Key files

```text
frontend/
  vite.config.ts            # dev proxy /api -> localhost:8000, @/ alias
  tailwind.config.js  postcss.config.js
  src/lib/                  # api.ts, auth.tsx, hooks.ts, roles.ts, types.ts, utils.ts
  src/components/ui/        # shadcn-style primitives
  src/components/           # AppShell (sidebar shell), shared.tsx
  src/features/inquiries/   # InquiryDetailPage (shared portal/workspace), InquiryTable
  src/pages/auth|customer|agent|admin/
apps/audit/{views,urls}.py  # /audit-logs/ read-only feed
config/api/v1/urls.py       # mounts apps.audit.urls
```

### 10.3 Notes & decisions

- **No hardcoded data** — every screen reads from the DRF API; empty states render when APIs return nothing.
- **JWT handling** — access token in `Authorization` header; on 401 the client silently rotates the refresh token once, then broadcasts logout.
- **Role model** — customers see only their own inquiries (enforced server-side); staff see the tenant queue; assignment/reassign/status actions are gated to lead/manager/admin in the UI *and* enforced by backend permissions.
- **Audit feed** — until a dedicated `AuditLog` model ships (roadmap Phase 10 backend), `/audit-logs/` merges the two existing append-only trails (`InquiryStatusHistory`, `AssignmentHistory`) into one feed — same response shape can be kept later.
- **SLA monitor** reads `/sla/instances/` + `/sla/report/`; escalation rules are created via `/sla/escalation-rules/` with policy/trigger/order/action.
- **Vite proxy** — dev server proxies `/api` to `http://localhost:8000`; production builds need the API origin configured (env-driven).

---

## 11. Phase 11 — Enterprise Reporting & Analytics ✅

> **Delivered:** `apps/reporting/` — a read-only analytics API under `/api/v1/reports/`
> covering all 12 required report types, five shared filters, pagination,
> CSV + Excel export and role-based access.
> **Status:** 333/333 backend tests pass (28 new in `tests/test_reporting.py`).

### 11.1 What was built

| Area | Delivered |
|---|---|
| Endpoints | `GET /reports/overview/` (KPI cards), `GET /reports/inquiries/` (paginated list), `GET /reports/agent-workload/`, `GET /reports/department-performance/`, `GET /reports/sla/` |
| Report metrics | Total / new / open / pending / on-hold / escalated / resolved / closed counts, open-work total, SLA compliance %, SLA breach count, average first-response time, average resolution time, per-agent workload, per-department performance, SLA first-response & resolution attainment rates |
| Filters | `date_from`/`date_to` (created-at range, date or datetime), `department`, `agent`, `priority`, `status` — one `ReportFilters` object applied consistently to every report, including SLA metrics via the inquiry join |
| Query design | All aggregation pushed into the database: single `Count(filter=Q(...))` aggregate for status counts, `Subquery` for first agent reply + `ExpressionWrapper`/`DurationField` for response time, same pattern for resolution time; workload/department reports are grouped `values().annotate()` queries — no row materialisation |
| Indexes | New composite indexes on `Inquiry`: `(tenant, assigned_agent)`, `(tenant, department)`, `(tenant, priority)`, `(tenant, resolved_at)` — migration `inquiries/0004` |
| Pagination | `StandardResultsSetPagination` (page-size 25, `page_size` override ≤ 100) on list endpoints; exports bypass pagination but cap at 10 000 rows |
| Export | `?export=csv` and `?export=xlsx` on every tabular endpoint; XLSX is a dependency-free OOXML writer (`zipfile` + inline strings) — no openpyxl required |
| Access control | All reports require tenant membership + Support Agent or above *within the tenant*; workload & department reports require Team Leader or above; plain agents are force-scoped to `assigned_agent=self` (a foreign `agent` param is narrowed, never widened); customers get 403 everywhere |

### 11.2 Key files

```text
apps/reporting/
  filters.py      # ReportFilters dataclass: param parsing/validation + queryset application
  analytics.py    # DB-side aggregates (counts, Subquery response time, SLA metrics, groupings)
  exporters.py    # rows_to_csv + minimal rows_to_xlsx (stdlib only), MAX_EXPORT_ROWS cap
  views.py        # five APIViews: filter parsing, agent self-scoping, export responses
  urls.py         # mounted at /api/v1/reports/
apps/inquiries/migrations/0004_*.py   # report indexes
config/api/v1/urls.py                 # mounts apps.reporting.urls
tests/test_reporting.py               # 28 integration tests
```

### 11.3 Notes & decisions

- **One filter object, one meaning** — `date_from`/`date_to` always bound `created_at`,
  so "inquiries raised in this window" is consistent across overview, lists, workload,
  department and SLA reports (SLA instances join through their inquiry).
- **Agent self-scoping is silent narrowing** — a plain `support_agent` who passes
  `?agent=<someone-else>` gets their own data, not an error; elevated roles keep full reach.
- **Response time = creation → first agent reply** (earliest `agent_reply` message,
  internal notes excluded by message type); inquiries with no reply are excluded from
  the average rather than counted as zero.
- **SLA compliance** = `met / (met + breached)` final instances × 100; `null` when nothing
  has been evaluated yet.
- **XLSX without dependencies** — a minimal SpreadsheetML package keeps the export honest
  (real `.xlsx`, opens in Excel) with zero new packages on Python 3.8.
- **Bug caught by tests** — `django.utils.dateparse.parse_datetime` accepts bare
  `YYYY-MM-DD` and returns midnight, which would have made `date_to` start-of-day;
  date-only strings are now detected first so `date_to` correctly means end-of-day.

## 12. Phase 12 — Enterprise Security & Quality Assurance ✅

> **Delivered:** full-application security review, a dedicated 32-test security
> suite, three vulnerability fixes, pytest/pytest-django migration, Playwright
> E2E scaffolding, a coverage report and `docs/security-audit.md`.
> **Status:** 366/366 backend tests pass under pytest; 7/7 Playwright E2E pass;
> **92%** statement coverage (`htmlcov/`).

### 12.1 What was done

| Area | Delivered |
|---|---|
| Security review | Manual audit of authn/z, RBAC, tenant isolation, object-level authz, injection, XSS, CSRF, rate limits, uploads, data exposure — see `docs/security-audit.md` |
| Security tests | `tests/test_security.py` — 32 tests: forged/tampered JWT, refresh replay, logout blacklist, reset-token abuse, account enumeration, cross-tenant & cross-customer 404s, tenant-header escalation, SQLi/XSS probes, CSRF (with `enforce_csrf_checks`), login & password-reset 429 throttles, upload abuse, mass-assignment, CSV injection |
| E2E tests | `frontend/e2e/` — Playwright + Chromium: login render, auth redirects, invalid-credential error, role-based landing, admin-area bounce for agents (`npm run test:e2e`) |
| Test runner | `pytest` + `pytest-django` (`pytest.ini`); entire legacy suite runs under pytest; added to `requirements/development.txt` |
| Coverage | `coverage run -m pytest` → **92%** total; HTML report at `htmlcov/index.html` |

### 12.2 Vulnerabilities found & fixed

| ID | Severity | Issue | Fix |
|---|---|---|---|
| F1 | High | `/users/` admin was platform-wide — any Manager could list/deactivate/re-role users of **other tenants**; role writes touched only platform roles so tenant demotions didn't stick (membership roles are unioned into effective roles) | `UserViewSet` is now tenant-scoped (members of `request.tenant` only, tenant Manager/Admin); new `set_user_tenant_roles` writes membership roles + reduces platform roles to `SYSTEM_ADMIN` |
| F2 | Medium | Non-UUID `agent`/`department`/`priority` report filters → unhandled 500 | UUID validation at filter parse → clean 400 |
| F3 | Medium | CSV export formula injection (`=`,`+`,`-`,`@`,tab,CR prefixes in user-controlled text) | Cells neutralised with a leading `'` in `rows_to_csv` |

### 12.3 Verified controls (no findings)

Argon2 hashing, JWT rotation + blacklist, token revocation on role/password
change, no account enumeration, deny-by-default permissions, tenant resolution
from identity (header can only select own memberships), 404-not-403 object
isolation, ORM-only queries (raw SQL limited to parameterised RLS), no
`dangerouslySetInnerHTML`/`mark_safe`, CSRF enforced for session auth, scoped
auth throttles, upload extension+MIME whitelist with server-generated paths,
explicit serializer fields (no `__all__`), RFC 7807 errors without internals,
sensitive-data log redaction.

### 12.4 Residual risks (documented in `docs/security-audit.md`)

JWT in `localStorage` (recommend httpOnly cookies/BFF), platform∪membership
role union semantics, RLS off on SQLite dev, attachment magic-byte sniffing,
and — explicitly — **no independent penetration test or certification** has
been performed; an external assessment is required before production sign-off.

## 13. Development Roadmap

Phases are sequenced so foundations (auth, RBAC, tenancy) precede dependent features. Each phase ends
with tests, docs updates, and an acceptance checkpoint.

### Phase 1 — System Architecture & Technical Planning ✅
- Requirements (FR/NFR), architecture + Mermaid diagram, ERD, API design, security design, ADRs,
  roadmap. See [docs/](docs/).

### Phase 2 — Django Backend Foundation ✅
- Project scaffolding, settings split, PostgreSQL, DRF, CORS/security, `.env`, custom user,
  modular apps, centralized exceptions, logging, versioning, health checks, Swagger. See §2.

### Phase 3 — Authentication & Authorization ✅
- Custom user, JWT auth, registration/login/logout, refresh rotation, password hashing & reset,
  profile, roles/permissions/mapping, activation, reusable permission classes, security controls.
- See §3.

### Phase 4 — Multi-Tenant Architecture ✅
- `tenants` lifecycle + settings; `accounts` membership & tenant resolution; tenant-aware departments
  & customers; tenant-aware managers / permissions; PostgreSQL RLS policies + tenant middleware; sample
  tenants. See §4 and [docs/tenant-isolation.md](docs/tenant-isolation.md).
- **Acceptance:** cross-tenant isolation tests pass; tenant-scoped RBAC enforced. ✅

### Phase 5 — Core Inquiry Management ✅
- `inquiries` — ticket CRUD, validated lifecycle state machine + status history, tenant-scoped
  categories and priority configuration, ticket-number generation.
- Search / filtering / sorting / pagination on the tenant-scoped inquiry API.
- **Acceptance:** an agent can create → assign → resolve/close a ticket end-to-end; customers see
  only their own inquiries. ✅

### Phase 6 — Customer Communication Module ✅
- `communications` — inquiry conversation: customer messages, agent replies, internal notes;
  attachments with secure upload validation; read/unread tracking; message-level authorization.
- **Critical:** internal notes are never visible to customers (selector + serializer + service).
- APIs: `GET/POST /inquiries/{id}/messages/`, `POST /inquiries/{id}/messages/read/`,
  `POST /inquiries/{id}/attachments/`, `GET /inquiries/{id}/attachments/{id}/download/`. See §6.
- **Acceptance:** a customer and an agent exchange messages on a ticket; internal notes are provably
  invisible to the customer. ✅

### Phase 7 — Assignment & Routing Engine ✅
- `routing` — agent domain (`AgentProfile`, `AgentSkill`, `AgentAvailability`) + immutable
  `AssignmentHistory`; four strategies (Manual, Round Robin, Least Workload, Skill-Based Routing);
  eligibility by availability, workload, department, category, priority, language and skills.
- Concurrency-safe, transactional assignment with duplicate prevention (partial unique constraint +
  row locking); manual reassignment; `agent_assigned` event. See §7.
- **Acceptance:** every strategy routes an inquiry to a valid, eligible agent; duplicate assignments
  are impossible; the full assignment trail is recorded and an event fires on each (re)assignment. ✅
- **Still pending in routing-adjacent scope:** `workflows` (multi-step, tiered escalation pipelines).

### Phase 8 — SLA Management & Escalation Engine ✅
- `sla` — business hours + holiday calendars, priority-based SLA policies (first-response & resolution
  targets), live per-inquiry clocks with absolute deadlines persisted in PostgreSQL, pause conditions,
  warning/breach detection, automatic escalation rules, and SLA reporting — driven by an idempotent
  Celery Beat sweep. See §8.
- **Acceptance:** deadlines are stored (not in-memory), timezone- and business-hours-correct; the sweep
  is idempotent and duplicate escalation events are impossible. ✅

### Phase 10 — Enterprise Frontend ✅ *(delivered early)*
- `frontend/` — React 19 + TypeScript + Vite SPA: Customer Portal, Agent Workspace and
  Management Dashboard experiences; role-based navigation; JWT auth with refresh rotation;
  TanStack Query data layer; RHF + Zod forms; Recharts analytics; shadcn-style UI kit.
- Read-only `GET /audit-logs/` endpoint added to feed the Audit Logs page.
- **Acceptance:** every screen is API-driven (no mock data); builds cleanly; backend tests
  unaffected (281/281). See §9.

### Phase 9 — Notifications & Realtime ✅ *(notifications core delivered)*
- `notifications` — **done:** Transactional Outbox + Celery relay/consumer + RabbitMQ + retries +
  dead-letter + idempotent in-app/email delivery + preferences/templates + delivery ledger + inbox API.
  See §9.
- **Still pending:** realtime updates via Django Channels; inbound/outbound email intake threading
  into the ticket conversation.
- **Acceptance (partial):** domain events reliably produce notifications end-to-end; email replies
  threading remains open.

### Phase 10 — Reporting & Audit ✅ *(reporting core delivered)*
- `reporting` — **done:** `/api/v1/reports/` overview, filtered inquiry list, agent workload,
  department performance and SLA reports; five shared filters; pagination; CSV + XLSX export;
  role-based access with agent self-scoping; DB-side aggregates + report indexes. See §11.
- `audit` — **partial:** read-only `/audit-logs/` feed exists; immutable audit log, retention,
  export and tamper evidence remain open.
- **Acceptance (partial):** SLA compliance & agent performance reports match source data
  (covered by `tests/test_reporting.py`).

### Phase 11 — Hardening, Observability & Scale ✅ *(security/QA core delivered)*
- **Done (as Phase 12):** full security review + fixes (cross-tenant user admin, filter 500s,
  CSV injection), `tests/test_security.py`, pytest migration, Playwright E2E, coverage report,
  `docs/security-audit.md`. See §12.
- **Still open:** metrics/tracing/alerting; performance tuning (PgBouncer, caching);
  secrets rotation; scale-out (horizontal workers, partitioning, tenant migration tooling);
  external penetration test / compliance assessment.
- **Acceptance (partial):** security controls verified by automated suite; load test,
  runbooks and DR drill remain open.

### Phase 12 — Extensions (post-MVP)
- SSO (SAML/OIDC), OpenSearch, AI auto-classification/suggested replies, native mobile, multi-region.

---

## 14. Milestone Summary

| Phase | Theme | Primary modules | Status |
|---|---|---|---|
| 1 | Architecture & Planning | — | ✅ Done |
| 2 | Backend Foundation | config, common, accounts | ✅ Done |
| 3 | Auth & Authorization | accounts, rbac | ✅ Done |
| 4 | Multi-Tenant Architecture | tenants, customers, accounts | ✅ Done |
| 5 | Inquiry Core | inquiries | ✅ Done |
| 6 | Customer Communication | communications | ✅ Done |
| 7 | Assignment & Routing | routing (+ workflows pending) | 🟡 Partial |
| 8 | SLA Management & Escalation | sla (+ Celery deadline sweep) | ✅ Done |
| FE | Enterprise Frontend | frontend/ (+ audit feed) | ✅ Done |
| 9 | Engagement | notifications (outbox→Celery→RabbitMQ, email+in-app) | ✅ Done (realtime pending) |
| 10 | Insight | reporting (API+exports), audit (feed only) | 🟡 Partial |
| 11 | Hardening | security audit + QA (reports/coverage/E2E) | 🟡 Partial |
| 12 | Extensions | integrations, future features | ⏳ |

---

## 15. Key Decisions Locked In

- **Modular Monolith** (ADR-001) — no microservices.
- **Shared-schema multi-tenancy + RLS** (ADR-002) — implemented in Phase 4 (`tenant_id` discriminator
  + optional PostgreSQL RLS backstop).
- **PostgreSQL** system of record (ADR-003); **RabbitMQ** broker (ADR-004); **Redis** for
  cache/sessions/Channels/locks (ADR-005).
- **Celery + Beat** for all async/SLA work (ADR-006).
- **REST + OpenAPI** contract (ADR-007); **JWT** auth (ADR-008).
- **Transactional outbox** for events (ADR-009); **RBAC + ABAC** hybrid (ADR-014).
- **Django 4.2 LTS** (Python 3.8 compatible) — Phase 2.
- **RFC 7807** error envelope + **deny-by-default** API — Phase 2.
- **SimpleJWT + rotating refresh + blacklist** authentication — Phase 3.
- **Argon2** password hashing + **role-groups-of-permissions** RBAC — Phase 3.
- **Tenant resolution from authenticated membership** (not the request) + `ContextVar` +
  tenant-aware default manager — Phase 4.
- **404 (not 403) for cross-tenant lookups**; RLS off in dev, enforced in production — Phase 4.
- **Inquiry lifecycle as a validated state machine** (`ALLOWED_TRANSITIONS`), with an immutable status
  history and transactional ticket-number allocation — Phase 5.
- **Customer privacy by selector** — non-staff callers see only inquiries they raised (`created_by`),
  cross-customer access returns `404` — Phase 5.
- **Internal-note confidentiality enforced at the query level** (selector), backed by serializer/service
  checks — a customer can never see or author an internal note (message or attachment) — Phase 6.
- **Message type derived from the sender's role** in the service layer; client-supplied `message_type` /
  `is_internal` are advisory only — Phase 6.
- **Authorized, streamed attachment downloads** (not raw media URLs) + server-generated, tenant-scoped
  storage paths; extension/MIME whitelist and a 10 MiB ceiling — Phase 6.
- **One atomic assignment write path** (`_commit_assignment`) shared by every routing strategy; duplicate
  prevention via a partial unique constraint on the *current* assignment (`is_current=True`) plus
  `select_for_update` — Phase 7.
- **Reuse `tenants.Department`** for routing (no duplicate department model); agents link to it by FK and
  routing filters by department — Phase 7.
- **Events via the `agent_assigned` signal** (minimal, testable hook, ready for Phase 9 Notifications);
  language matching evaluated in Python for SQLite portability — Phase 7.
- **SLA deadlines as persisted absolute timestamps in PostgreSQL** (no in-memory timers); a Celery Beat
  sweep is the only clock, so correctness survives restarts and scales horizontally — Phase 8.
- **`policy_snapshot` frozen onto each SLA instance** at start — later policy edits cannot move a live
  deadline — Phase 8.
- **Business-minutes arithmetic as pure, DB-free functions** (`sla/business_hours.py`) — window-,
  holiday- and timezone-aware (Python 3.8 via `backports.zoneinfo`); an empty schedule degrades to 24×7
  — Phase 8.
- **Duplicate prevention at the database level** for SLA — partial unique constraints on the live
  instance (one clock per inquiry) and on `(instance, rule, trigger)` escalation events — Phase 8.

---

## 16. Assumptions / Notes

1. **No PostgreSQL/Docker on the current machine** → local verification used the `DB_ENGINE=sqlite3`
   fallback. Production/`.env.example` remain configured for PostgreSQL.
2. **Python 3.8** runtime → pinned to Django 4.2 LTS and Python-3.8-compatible dependency versions.
3. **Email is normalised** with Django's `normalize_email` (domain lower-cased); duplicate detection
   uses a case-insensitive check.
4. **Tenant roles are per-membership** (Phase 4) — platform roles still exist and are unioned with
   membership roles for effective-role checks.
5. **Local SQLite lacks the JSON1 extension** → `common/sqlite_json1.py` registers pure-Python JSON1
   functions so `models.JSONField` works on the dev fallback (no-op on PostgreSQL).

---

## 17. Open Questions / To Confirm

1. ~~Confirm shared-schema tenancy vs schema-per-tenant for launch~~ — **done (Phase 4):** shared
   schema + `tenant_id` + optional PostgreSQL RLS. Revisit at scale-out (Phase 10) if a subset of
   tenants needs physical isolation.
2. Confirm MFA requirement for Managers/Admins at launch (flag `is_mfa_enabled` exists; flow pending).
3. Confirm JWT token lifetimes / refresh rotation policy for production (currently 15 min / 7 days).
4. Confirm target deployment environment (single-region provider, orchestrator choice).
5. Confirm whether RLS is enabled by default in staging (`TENANT_RLS_ENABLED`) alongside production.
6. Confirm attachment storage backend for production (local `FileField` today; S3/object storage with
   signed, short-lived URLs is the natural next step) and whether antivirus scanning is required.

---

## 18. Immediate Next Step

**Phase 9 (Event-Driven Notification System) is complete** — 8 domain events flow through the
Transactional Outbox → Celery relay (Beat) → RabbitMQ → idempotent consumer delivering in-app +
email notifications with retries, dead-lettering and a delivery ledger. Run the pipeline with
`python manage.py runserver` + `celery -A config worker -l info` + `celery -A config beat -l info`.

**Phase 10 (Enterprise Frontend) is complete** — the React SPA in `frontend/` covers the Customer
Portal, Agent Workspace and Management Dashboard, all wired to `/api/v1/` (including the new
`/notifications/` inbox endpoints). Run it with `cd frontend && npm install && npm run dev`.

**Phase 11 (Enterprise Reporting & Analytics) is complete** — `/api/v1/reports/` serves the
overview KPIs, filtered/paginated inquiry lists, agent workload, department performance and SLA
reports with CSV + XLSX export and role-based access (agents self-scoped). See §11.

**Phase 12 (Enterprise Security & Quality Assurance) is complete** — the full-application
security review is documented in `docs/security-audit.md`; three vulnerabilities were found and
fixed (cross-tenant user administration, report-filter 500s, CSV formula injection); the suite now
runs under pytest/pytest-django (366 tests, 92% coverage, `htmlcov/`) plus 7 Playwright E2E specs.

**Remaining open scope:** `workflows` app (multi-step escalation pipelines), realtime push via
Django Channels, email intake threading, dedicated immutable audit log + retention/export,
materialized views / read-replica routing / scheduled report delivery, and **hardening
remainder** (observability, performance tuning, secrets rotation, scale-out, external pen-test).
The next phase will not start until this one is reviewed/approved.
