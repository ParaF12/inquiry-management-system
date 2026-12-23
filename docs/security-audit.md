# Security Audit — Phase 12

> **Scope:** full-application review of the Enterprise Inquiry Management System
> (Django 4.2 / DRF backend + React/TypeScript frontend), covering authentication,
> authorization, RBAC, tenant isolation, object-level authorization, injection,
> XSS, CSRF, rate limiting, file uploads and sensitive-data exposure.
>
> **Method:** manual code review + an automated security test suite
> (`tests/test_security.py`, 32 tests) + the existing 334-test regression suite
> (366 total, all passing) + Playwright E2E checks (7 tests).
>
> **Important:** this is an *internal* engineering audit. It is **not** an
> independent penetration test or certification. No security certification is
> claimed. Findings marked *Residual* require either architectural work or an
> external assessment before production sign-off.

---

## 1. Findings summary

| # | Severity | Area | Finding | Status |
|---|----------|------|---------|--------|
| F1 | **High** | Authorization / tenant isolation | `UserViewSet` (`/api/v1/users/`) was platform-wide: any user with the Manager role could list, deactivate and re-role users of **every** tenant. Role writes also touched only platform roles, so tenant-level demotions did not take effect (membership roles are unioned into effective roles). | **Fixed** (§3.1) |
| F2 | Medium | Input validation | Report filters `agent`/`department`/`priority` accepted arbitrary strings; a non-UUID value raised an unhandled `ValidationError` → HTTP 500. | **Fixed** (§3.2) |
| F3 | Medium | Export security | CSV exports did not neutralise spreadsheet formula injection — a user-controlled inquiry subject beginning with `=`, `+`, `-`, `@`, tab or CR would execute as a formula when opened in Excel. | **Fixed** (§3.3) |
| F4 | Low | Test fidelity | The Django test client bypasses CSRF checks unless `enforce_csrf_checks=True`; the CSRF regression test initially could not detect a real failure. | **Fixed** (test corrected, control verified) |
| F5 | Info | Architecture | JWTs are stored in `localStorage` (XSS-exfiltratable) and `SessionAuthentication` is enabled alongside JWT. CSRF is still enforced for session auth; the SPA uses Bearer tokens only. | **Documented residual** (§5) |
| F6 | Info | Rate limiting | The generic `anon` throttle can never fire on authenticated-required endpoints (DRF checks permissions before throttles); anonymous protection relies on the scoped auth throttles, which are correctly configured. | **Documented** (§4.6) |

No SQL injection, XSS, authentication-bypass or file-upload bypass vulnerabilities
were found. Details per area below.

---

## 2. Controls verified (no findings)

### 2.1 Authentication

- Email + password login via `djangorestframework-simplejwt`; **Argon2** password
  hashing with PBKDF2 fallback (`PASSWORD_HASHERS`).
- Short-lived access tokens (15 min) + **rotating refresh tokens with blacklist
  reuse detection** (`ROTATE_REFRESH_TOKENS`, `BLACKLIST_AFTER_ROTATION`).
- `UPDATE_LAST_LOGIN`; inactive accounts cannot authenticate (401).
- Token revocation on password change/reset, deactivation and role change
  (`revoke_user_tokens` blacklists every outstanding refresh token).
- Password reset uses Django's `default_token_generator` (signed, expiring);
  the request endpoint returns an identical 202 for existing and unknown emails
  (**no account enumeration**); login returns an identical 401 detail for bad
  password vs unknown email.
- Self-registration always grants the **Customer** role — privilege fields
  (`is_staff`, `is_superuser`, `roles`) are not writable through any serializer
  (`write_only` passwords, explicit `fields` tuples everywhere, no `__all__`).

### 2.2 Authorization & RBAC

- Deny-by-default: `DEFAULT_PERMISSION_CLASSES = [IsAuthenticated]`; every
  endpoint layers tenant membership + role checks on top.
- Platform RBAC (`apps/rbac`) + tenant-scoped roles
  (`effective_tenant_role_codes` = platform ∪ membership roles).
- Permission classes verified: `IsTenantMember`, `HasTenantRole`,
  `IsTenantManagerOrAdmin`, `IsTenantSupportAgentOrAbove`, report-level
  Team-Leader+ gates, agent self-scoping on reports.
- Admin cannot deactivate their own account; role changes revoke tokens.

### 2.3 Tenant isolation & object-level authorization

- Tenant is resolved **from the authenticated identity's memberships** — never
  trusted from the request. `X-Tenant-Id` / `?tenant=` can only *select* among
  the caller's own memberships; a foreign reference → 403 (tested).
- `TenantScopedModel` + tenant-aware default manager filter every query;
  `TenantContextMiddleware` binds/clears context per request.
- Cross-tenant and cross-customer object access returns **404, not 403** —
  existence is not leaked (tested for inquiries, messages, attachments,
  SLA instances, users).
- Optional PostgreSQL **Row-Level Security** backstop (`TENANT_RLS_ENABLED`,
  on by default in production settings; no-op on the SQLite dev fallback).

### 2.4 Injection

- **SQL injection:** all data access is via the ORM; the only raw SQL is in
  migrations and the parameterised `set_config()` RLS call. Probe payloads
  (`' OR '1'='1`, `UNION SELECT`, `DROP TABLE`) in search/order/filter params
  return 200/400 — never 500 or data (tested).
- **XSS:** no `dangerouslySetInnerHTML`, no `|safe`/`mark_safe` in templates;
  stored payloads (`<script>`, `onerror=`) round-trip as inert JSON strings —
  React escapes on render (tested at API level; E2E covers rendering paths).
- **CSV formula injection:** fixed — see F3.
- **Header injection:** attachment `Content-Disposition` filenames are
  sanitised (`_safe_filename` strips quotes/CR/LF).

### 2.5 CSRF

- `CsrfViewMiddleware` enabled; DRF `SessionAuthentication` enforces CSRF on
  unsafe methods — verified with `Client(enforce_csrf_checks=True)` (403
  without token). JWT Bearer auth is not an ambient credential, so the SPA's
  token-based writes correctly bypass CSRF.

### 2.6 Rate limiting

- Scoped throttles on auth endpoints: `register` 10/hour, `login` 10/min,
  `token_refresh` 30/min, `password_reset` 5/hour — verified 429s in tests.
- Global `anon` 60/min + `user` 600/min defaults apply where reachable.

### 2.7 File upload security

- Extension **and** declared-MIME whitelist, 10 MiB ceiling, non-empty check.
- Server-generated storage paths (`attachments/{tenant}/{inquiry}/{uuid}{ext}`)
  — client filenames never reach the filesystem; traversal suffixes dropped.
- Max 10 attachments per message; downloads go through an authorised,
  tenant-scoped endpoint (never raw media URLs); `Content-Disposition:
  attachment` + `X-Content-Type-Options: nosniff`.

### 2.8 Sensitive data exposure

- Serialisers expose explicit field lists; passwords `write_only`; no password
  hash or Argon2 string appears in any API payload (tested across
  `/auth/me/`, `/users/`, `/inquiries/`).
- RFC 7807 error envelope — no stack traces or SQL in error responses (tested).
- `SensitiveDataFilter` redacts passwords/tokens/Authorization headers from logs.
- Production settings: `DEBUG=False`, HTTPS redirect, HSTS, secure/SameSite
  cookies, `ALLOWED_HOSTS` from env, `CSRF_TRUSTED_ORIGINS` from env.

---

## 3. Vulnerabilities found & fixed

### 3.1 F1 — Cross-tenant user administration (High) — FIXED

**Before:** `UserViewSet` used `IsManagerOrAdmin` (platform roles) and
`list_users()` returned *every* user. A Manager of tenant A could list,
deactivate and re-role users belonging to tenant B. Additionally,
`set_user_roles_by_codes` wrote only `user.roles` (platform), while tenant
authorization unions platform **and** membership roles — so demoting an agent
left their membership grants intact and privileges survived.

**After:**
- `UserViewSet` is `TenantScopedViewMixin` + `[IsAuthenticated, IsTenantMember,
  HasTenantRole(MANAGER, SYSTEM_ADMIN)]`; `get_queryset()` returns only users
  with an active membership in `request.tenant`. Foreign users → 404.
- New `set_user_tenant_roles(user, tenant, codes)` writes the **membership**
  roles for that tenant and reduces platform roles to `SYSTEM_ADMIN` only —
  tenant role changes take effect immediately *and* cannot leak privileges
  into other tenants.
- Regression coverage: `tests/test_rbac.py::UserManagementTests` (tenant
  fixtures + foreign-user invisibility), `tests/test_security.py`
  (demotion revokes access on the very next request).

### 3.2 F2 — Report filter 500s (Medium) — FIXED

`ReportFilters` now validates `agent`/`department`/`priority` as UUIDs at parse
time → clean 400. (Date-only `YYYY-MM-DD` handling was also corrected in
Phase 11 follow-up.)

### 3.3 F3 — CSV formula injection (Medium) — FIXED

`rows_to_csv` prefixes cells beginning with `= + - @ \t \r` with `'`. XLSX
cells are written as literal inline strings (not formulas), so no change was
needed there. Covered by `CsvInjectionTests`.

---

## 4. Test coverage added this phase

| Suite | Tests | What it proves |
|---|---|---|
| `tests/test_security.py` | 32 | AuthN edge cases (tampered/forged JWT, refresh replay, logout blacklist, reset-token abuse, enumeration), RBAC denials, tenant-header escalation, cross-tenant/customer 404s, SQLi/XSS probes, CSRF, login & password-reset throttles, upload abuse, sensitive-data & mass-assignment probes, CSV injection |
| `tests/test_rbac.py` (updated) | +1 | Tenant-scoped user admin: foreign users invisible/unactionable |
| `frontend/e2e/*.spec.ts` | 7 | Playwright: login render, auth redirects, invalid-credential error, role-based landing + admin-area bounce |

Existing suites already cover: concurrent assignment (`test_routing.py`),
SLA lifecycle/breach/idempotency (`test_sla.py`), tenant isolation
(`test_tenants.py`), internal-note confidentiality & upload rules
(`test_communications.py`), JWT rotation (`test_auth.py`).

**Runner:** `pytest` + `pytest-django` (`pytest.ini`, dev requirements updated);
the legacy `manage.py test` suite is fully collected and passing under pytest
(366 tests). E2E: `cd frontend && npm run test:e2e` (requires seeded backend).

---

## 5. Residual risks & recommendations

1. **JWT in `localStorage`** — readable by any XSS payload. The app has no
   `dangerouslySetInnerHTML` today, but a future XSS would exfiltrate tokens.
   *Recommendation:* move to `httpOnly` Secure cookies (requires CSRF token
   flow — `SessionAuthentication` is already in place) or a BFF pattern;
   schedule for the hardening phase.
2. **Platform vs tenant roles union** — `effective_tenant_role_codes` unions
   global and membership roles. F1 fixed the *write* path; a platform-level
   `SYSTEM_ADMIN` still implies access in every tenant (by design). A future
   refactor could make tenant roles fully authoritative per tenant.
3. **RLS is off in development** (SQLite) — tenant isolation currently rests on
   the application layer. Enable `TENANT_RLS_ENABLED` + PostgreSQL in staging/
   production (already the production default) and verify with the provided
   `rls_enabled` checks.
4. **Attachment content sniffing** — validation trusts declared extension +
   MIME; a polyglot file could still slip. *Recommendation:* add magic-byte
   sniffing (e.g. `python-magic`) and/or async AV scanning before production.
5. **No independent assessment** — this audit is internal. Before production
   sign-off, commission an external penetration test and/or a formal
   compliance assessment; do not represent this document as certification.
6. **Coverage** — see the generated coverage report (`htmlcov/`,
   `.coverage`) for per-module numbers; views/serializers for admin surfaces
   are the thinnest areas.

---

## 6. Verification commands

```powershell
# Full backend suite (pytest)
.venv\Scripts\python -m pytest tests -q

# Security suite only
.venv\Scripts\python -m pytest tests/test_security.py -q

# Coverage report
.venv\Scripts\python -m coverage run -m pytest tests -q
.venv\Scripts\python -m coverage report
.venv\Scripts\python -m coverage html   # -> htmlcov/index.html

# Frontend E2E (needs: runserver + seed_tenants + vite dev)
cd frontend
npm run test:e2e
```
