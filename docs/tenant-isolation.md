# Enterprise Inquiry Management System — Tenant Isolation Strategy

> **Phase:** 4 — Multi-Tenant Architecture
> **Model:** Shared database · shared schema · `tenant_id` discriminator
> **Enforcement:** deny-by-default at the API, service and database layers
> **Version:** 1.0

---

## 1. Goal

A tenant (organisation/workspace) is the isolation boundary. **No request may
read or mutate another tenant's data under any circumstance**, even if
application code forgets to filter. This document describes how the platform
achieves that with PostgreSQL + Django ORM.

---

## 2. Tenancy model

| Decision | Choice |
|---|---|
| Isolation model | Shared database, shared schema, `tenant_id` discriminator column |
| Tenant identity | `tenants.Tenant` (UUID primary key, unique `slug`) |
| Tenant-owned rows | Every model inheriting `tenants.models.TenantScopedModel` (adds `tenant` FK) |
| User ↔ tenant | `tenants.Membership` (a global `accounts.User` may belong to many tenants) |
| Per-tenant roles | Carried on the membership (`Membership.roles`), unioned with platform roles |
| Soft delete | Tenant-scoped rows are soft-deleted (`deleted_at`) so history is preserved |

Rationale for shared schema + RLS over schema-per-tenant is recorded in ADR-002
(see [architecture-decisions.md](architecture-decisions.md)).

---

## 3. Defense in depth

Tenant isolation is enforced **independently at four layers**. A mistake at one
layer does not compromise the others.

```mermaid
flowchart TB
    L1["L1 · Context — tenant resolved once from the authenticated identity"]
    L2["L2 · Manager — TenantManager auto-filters every tenant-scoped query"]
    L3["L3 · API — tenant-aware permission classes + deny-by-default"]
    L4["L4 · Database — PostgreSQL Row-Level Security policy (fail-closed)"]
    L1 --> L2 --> L3 --> L4
```

### L1 — Tenant context resolution

* The active tenant is stored in a `contextvars.ContextVar`
  (`apps/tenants/context.py`) — isolated per request/async task, never shared
  across threads.
* `apps/tenants/services.resolve_tenant_for_user(user, reference)` is the **only**
  way a tenant is chosen:

  | Input | Result |
  |---|---|
  | No reference | The caller's default membership, else their first membership, else `None` |
  | Reference (slug or UUID) the caller is a member of | That tenant |
  | Reference the caller is **not** a member of | `TenantAccessDenied` (→ HTTP 403) |
  | Reference that does not exist / is malformed | `TenantAccessDenied` (→ HTTP 403), never a 500 |
  | Platform superuser + any reference | That tenant (explicit administrative exception) |

* **A client-supplied tenant id can only *select* among the caller's own
  memberships. It can never *grant* access.** This is the core security
  property of the phase.
* `TenantContextMiddleware` clears the context before and after every request so
  a reused worker thread cannot leak one tenant into the next. It does **not**
  resolve the tenant — JWT authentication only runs later, inside DRF.
* `TenantScopedViewMixin.perform_authentication` binds the tenant **after**
  authentication and **before** permission/throttle checks, so every downstream
  component sees a consistent tenant.

### L2 — Tenant-aware default manager

* `TenantManager` is the **default** manager (`objects`) of every
  `TenantScopedModel`. Its queryset is filtered to the current tenant
  automatically, so a forgotten `.filter(tenant=...)` fails closed.
* The tenant discriminator defaults from the context on `save()`, so callers
  cannot forget to stamp it.
* Privileged, cross-tenant reads (platform administration, resolution, data
  jobs, tests) must opt out **explicitly** via `Model.all_objects`.

### L3 — Tenant-aware API authorization

* Every tenant-scoped endpoint is protected (`IsAuthenticated` + `IsTenantMember`
  by default; writes add a tenant role requirement).
* Cross-tenant object lookups return **404**, not 403, so tenant existence is
  not leaked.
* Tenant-aware permission classes (`apps/tenants/permissions.py`):
  `IsTenantMember`, `TenantRoleRequired` / `HasTenantRole(*codes)`,
  `IsTenantManagerOrAdmin`, `IsTenantSupportAgentOrAbove`.
* Clients may select one of their own tenants via the `X-Tenant-Id` header or
  `?tenant=` query parameter. Either way the value is validated by L1.

### L4 — PostgreSQL Row-Level Security (fail-closed backstop)

* Migration `tenants/migrations/0002_row_level_security.py` enables RLS and
  creates a `tenant_isolation` policy on every tenant table:

  ```sql
  ALTER TABLE <table> ENABLE ROW LEVEL SECURITY;
  CREATE POLICY tenant_isolation ON <table>
      USING      (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid)
      WITH CHECK (tenant_id = NULLIF(current_setting('app.current_tenant', true), '')::uuid);
  ```

  When no tenant is set the predicate is `NULL`, so **no rows are visible** and
  **no rows may be inserted** — fail closed.
* The active tenant is published per request with
  `SELECT set_config('app.current_tenant', '<uuid>', false)` (see
  `apps/tenants/db.py`).
* Tables covered: `tenants_department`, `tenants_membership`,
  `customers_company`, `customers_customer` (extend `TENANT_TABLES` as new
  tenant-owned tables land).
* Gated by `TENANT_RLS_ENABLED` — default **False** in `base.py` (so the SQLite
  fallback and CI work), **True** in `production.py`.

**Production requirement:** the application DB role must **not** own these
tables (owners bypass RLS by default). Use a dedicated owner/migration role and
grant the application role only `SELECT/INSERT/UPDATE/DELETE`.

---

## 4. Database constraints

Beyond RLS, the schema itself prevents ambiguous or cross-tenant-duplicated data:

| Constraint | Table | Purpose |
|---|---|---|
| `uniq_active_tenant_slug` | `tenants_tenant` | One live tenant per slug (soft-deleted slugs may be reused) |
| `uniq_active_membership_per_tenant_user` | `tenants_membership` | A user is a member of a given tenant at most once |
| `uniq_active_department_code_per_tenant` | `tenants_department` | Department codes are unique *within* a tenant |
| `uniq_active_company_name_per_tenant` | `customers_company` | Company names are unique *within* a tenant |
| `uniq_active_customer_email_per_tenant` | `customers_customer` | Customer emails are unique *within* a tenant (the same email may exist in different tenants) |

All are partial unique constraints (`WHERE deleted_at IS NULL`) so soft-deleted
rows do not block re-creation. The `tenant` foreign key uses `on_delete=PROTECT`
so tenant data is never silently cascade-deleted.

---

## 5. Endpoints

| Method | Path | Authorization |
|---|---|---|
| `GET` | `/api/v1/tenants/` | System Administrator |
| `POST` | `/api/v1/tenants/` | System Administrator |
| `GET` | `/api/v1/tenants/current/` | Any authenticated member (their bound tenant + effective config) |
| `GET` | `/api/v1/tenants/{id}/config/` | Own tenant; platform admins may read any (404 for others) |
| `PATCH` | `/api/v1/tenants/{id}/config/` | System Administrator |
| `GET/POST` … | `/api/v1/departments/` | Tenant member to read; Manager/Admin to write |
| `GET` … | `/api/v1/memberships/` | Tenant member to read; Manager/Admin to write |
| `GET/POST` … | `/api/v1/companies/`, `/api/v1/customers/` | Tenant member to read; Support Agent+ to write |

---

## 6. Sample development tenants

`python manage.py seed_tenants` idempotently creates:

| Slug | Tenant | Plan | Departments | Members |
|---|---|---|---|---|
| `acme` | Acme Corporation | enterprise | Support, Sales | `acme.manager@example.com` (Manager), `acme.agent@example.com` (Support Agent) |
| `globex` | Globex Industries | standard | Helpdesk | `globex.manager@example.com` (Manager), `globex.agent@example.com` (Support Agent) |

Plus a platform administrator `root@example.com` (System Administrator,
superuser). All demo accounts use the password `Str0ng!Passw0rd`.

---

## 7. Test coverage

`tests/test_tenants.py` (48 tests) asserts the isolation properties, including:

* **Cross-tenant access attempts** — selecting a foreign tenant via header or
  query param → 403; malformed tenant id → 403 (never 500); retrieving another
  tenant's customer/department by id → 404; reading another tenant's config →
  404; referencing a foreign company/parent department → 400.
* **Resolver semantics** — default membership, in-membership selection,
  denial for non-members, superuser exception, inactive membership, and the
  union of platform + tenant roles.
* **Manager scoping** — the default manager sees only the bound tenant; foreign
  rows are invisible even by primary key; `save()` stamps the context tenant.
* **Constraints** — tenant slug, per-tenant membership, per-tenant company name,
  per-tenant customer email, per-tenant department code (and cross-tenant
  reuse where allowed).
* **RLS evaluation** — RLS reports inactive off PostgreSQL; the DB setting is a
  safe no-op there; the migration targets every tenant table with the
  `app.current_tenant` predicate; the migration is a no-op off PostgreSQL.

---

## 8. Local development note (SQLite fallback)

The SQLite fallback used for local dev / CI cannot enforce RLS, so isolation
relies on L1–L3 there. Some Windows Python builds ship a SQLite compiled
*without* the JSON1 extension, which breaks `models.JSONField` system checks;
`common/sqlite_json1.py` registers pure-Python equivalents of the JSON1
functions **on SQLite connections only** so local dev and CI keep working.
PostgreSQL (the system of record) is unaffected. This shim is a development
convenience only and never participates in tenant isolation.
