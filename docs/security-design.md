# Enterprise Inquiry Management System — Security Design

> **Phase:** 1 — System Architecture & Technical Planning
> **Model:** Defense in depth · tenant-first isolation · deny-by-default · least privilege
> **Version:** 1.0

---

## 1. Security Objectives

1. **Tenant isolation** — no tenant can read or mutate another tenant's data under any circumstance.
2. **Least privilege** — every request is authorized against role, scope and object ownership.
3. **Confidentiality & integrity** — data encrypted in transit and at rest; messages immutable.
4. **Accountability** — every privileged/state-changing action is auditable and tamper-evident.
5. **Resilience** — the system degrades safely; failures never bypass authorization.
6. **Compliance-ready** — supports GDPR-style data subject rights within tenant scope.

---

## 2. Layered Security Model

```mermaid
flowchart TB
    L1["L1 · Edge: TLS, WAF rules, rate limit at LB"]
    L2["L2 · Transport & Session: JWT/MFA, secure cookies, CORS"]
    L3["L3 · Application: tenant middleware, authz, throttling, input validation"]
    L4["L4 · Domain: service-layer business rules, state machine guards"]
    L5["L5 · Data: tenant default manager, PostgreSQL RLS, least-privilege DB roles"]
    L6["L6 · Infrastructure: network segmentation, secrets, encrypted volumes"]
    L1 --> L2 --> L3 --> L4 --> L5 --> L6
```

Authorization is enforced independently at **L3 (API)**, **L4 (services)** and **L5 (RLS)** — a
failure at one layer does not compromise the others.

---

## 3. Tenant Isolation (the primary control)

| Mechanism | Description |
|---|---|
| Request context | Tenant resolved from `X-Tenant-Id` header / subdomain / JWT claim, then attached to the request |
| DB session | `SET LOCAL app.current_tenant = '<uuid>'` per request/transaction |
| RLS policies | PostgreSQL `CREATE POLICY` with `USING (tenant_id = current_setting('app.current_tenant')::uuid)` on every tenant table |
| Default manager | `TenantAwareManager` auto-filters by tenant as a second guard |
| Least-privilege DB roles | App role lacks `BYPASSRLS`; only migration/admin role can cross tenants |
| Object checks | Object-level permission on top of RLS (e.g., customer may only read own tickets) |
| Tests | Automated isolation tests assert zero cross-tenant rows for every endpoint |

> **Defense in depth:** even if application code forgets a filter, RLS still returns no foreign rows.
> `404` (not `403`) is returned for cross-tenant lookups to avoid leaking existence.

---

## 4. Authentication

| Actor | Method |
|---|---|
| SPA users (all roles) | Email + password → JWT access (≈15 min) + rotating refresh; **MFA/TOTP** for Admin/Manager |
| Customers (portal) | Same JWT flow, scoped to customer role & own records |
| Integrations (M2M) | Per-tenant API tokens with granular **scopes**, hashed at rest |
| Inbound webhooks | HMAC signature verification + IP allow-list + replay protection |

**Controls**
- Passwords hashed with **Argon2** (Django default pick) and strength policy (NIST-aligned).
- Refresh-token **rotation + reuse detection**; revocation list in Redis.
- Login throttling / lockout after repeated failures; anomaly/geo signals logged.
- Sessions invalidated on password change / role change.
- Brute-force protection and CAPTCHA hooks on public endpoints.

---

## 5. Authorization (RBAC + ABAC)

Two combined models:
- **RBAC** — roles grant permissions (`resource.action`), configured per tenant.
- **ABAC / scoping** — data visibility depends on the actor's relationship to the record
  (own / team / tenant / platform).

### 5.1 Role → Scope

| Role | Data scope | Tenant scope |
|---|---|---|
| Customer | own inquiries, own messages | own tenant only |
| Support Agent | own + assigned queue/team tickets | own tenant |
| Team Leader | all tickets of their team(s) + team reports | own tenant |
| Manager | all tenant tickets, users, SLA, reports | own tenant |
| System Administrator | platform: tenants, global config | cross-tenant (governed, audited) |

### 5.2 Permission Matrix (fine-grained)

Legend: ✅ full · ◐ limited/subset · — none

| Permission | Customer | Agent | Team Leader | Manager | Sys Admin |
|---|:--:|:--:|:--:|:--:|:--:|
| `ticket.create` | ◐ own | ✅ | ✅ | ✅ | ✅ |
| `ticket.view` | ◐ own | ◐ queue | ✅ team | ✅ tenant | ✅ platform |
| `ticket.update` | — | ◐ assigned | ✅ | ✅ | ✅ |
| `ticket.assign` | — | — | ✅ | ✅ | ✅ |
| `ticket.close` | — | ◐ assigned | ✅ | ✅ | ✅ |
| `comment.internal` | — | ✅ | ✅ | ✅ | ✅ |
| `customer.manage` | — | ✅ | ✅ | ✅ | ✅ |
| `customer.merge` | — | — | — | ✅ | ✅ |
| `sla.configure` | — | — | — | ✅ | ✅ |
| `escalation.configure` | — | — | ✅ | ✅ | ✅ |
| `user.manage` | — | — | ◐ team | ✅ tenant | ✅ platform |
| `role.manage` | — | — | — | ✅ tenant | ✅ platform |
| `tenant.manage` | — | — | — | — | ✅ |
| `report.view` | ◐ own | ◐ queue | ◐ team | ✅ tenant | ✅ platform |
| `audit.view` | — | — | ◐ team | ✅ tenant | ✅ platform |

**Enforcement**
- DRF permission classes combine `HasRole` + `HasScope` + `HasObjectPermission`.
- Default is **deny**: a view without an explicit permission class is inaccessible.
- Services re-check authorization for state transitions (never trust the view layer alone).
- Sensitive actions (impersonation, tenant suspend, data export) require **step-up auth** and write
  an audit record with before/after.

---

## 6. Data Protection

| Aspect | Control |
|---|---|
| In transit | TLS 1.2+ everywhere (client↔LB↔services); HSTS; secure cookies |
| At rest | Full-disk/volume encryption (DB, backups, object storage); KMS-managed keys |
| Sensitive fields | Column-level encryption (e.g., contact phone/ID) for PII where required |
| Backups | Encrypted, access-restricted, tested restores; RPO=0 for commits |
| Secrets | Externalized (env/Vault), never in source; rotation policy; no secrets in logs |
| Data lifecycle | Soft delete + retention policy; GDPR export & erasure per data subject |
| Object storage | Pre-signed, time-limited URLs; per-tenant prefixes; virus scan on upload |

---

## 7. Application Security Controls (OWASP Top 10)

| Risk | Mitigation |
|---|---|
| A01 Broken Access Control | RLS + object-level perms + deny-by-default + isolation tests |
| A02 Cryptographic Failures | TLS everywhere, at-rest encryption, Argon2, no weak ciphers |
| A03 Injection | ORM parameterization, no raw SQL with interpolation, JSONB validated |
| A04 Insecure Design | Threat modeling, layered authz, least privilege, secure defaults |
| A05 Security Misconfiguration | Hardened Django settings, `DEBUG=False`, security headers, minimal image |
| A06 Vulnerable Components | Dependency scanning (pip-audit/npm audit) in CI, pinned versions |
| A07 Auth Failures | MFA, throttling, rotation, reuse detection |
| A08 Data Integrity Failures | Signed webhooks, immutable audit, CI supply-chain checks |
| A09 Logging Failures | Structured security logging + alerting, audit trail |
| A10 SSRF | Egress allow-list, validate/deny internal URLs on webhooks/integrations |

**Additional hardening**
- CSRF protection for cookie-authenticated flows; strict CORS allow-list for the SPA.
- Content-Security-Policy, `X-Content-Type-Options`, `Referrer-Policy`, frame-ancestors.
- Strict upload validation (type/size), stored outside webroot, served via signed URLs.
- Serializer-level mass-assignment protection (explicit field allow-lists).
- Parameterized filtering; pagination caps to prevent resource exhaustion.

---

## 8. Audit & Accountability

`audit_log` captures (append-only, tamper-evident):

| Field | Example |
|---|---|
| tenant_id | scope of the action |
| actor_id | user or `system` |
| action | `ticket.assigned`, `role.updated`, `tenant.suspended` |
| target_type / target_id | affected entity |
| before / after | JSONB diffs for state changes |
| ip_address / user_agent | request provenance |
| created_at | UTC timestamp |
| trace_id | correlates with logs/traces |

**Rules**
- Application DB role has **INSERT-only** (no UPDATE/DELETE) on audit tables.
- Periodic hash-chaining / export to WORM storage for tamper evidence.
- Audited categories: authentication, authorization changes, tenant lifecycle, config changes, data
  export/erasure, impersonation, SLA/escalation rule changes.
- Retention configurable per tenant/compliance regime (FR-AUD-05).

---

## 9. Network & Infrastructure Security

- Private network for databases/brokers; only the LB is public.
- Service-to-service on an internal network; no direct DB exposure.
- Containers run as non-root, read-only root FS where feasible, minimal base images.
- Secrets injected at runtime; images contain no credentials.
- WAF + rate limiting at the edge; DDoS protections at the provider.
- Regular patching & vulnerability scanning of images and dependencies.
- Infrastructure changes audited; least-privilege service accounts.

---

## 10. Privacy & Compliance

| Requirement | Approach |
|---|---|
| Data subject access (GDPR Art.15) | Tenant-scoped export job → machine-readable archive |
| Right to erasure (Art.17) | Anonymization/pseudonymization preserving referential integrity; audit retained |
| Data minimization | Collect only needed fields; custom fields tenant-controlled |
| Data residency | Single-region initial; documented path to regional deployments |
| Consent & notifications | Notification preferences + lawful-basis tracking for marketing channels |
| Breach readiness | Logging, alerting, isolation runbooks for rapid scoping |

---

## 11. Security Verification & Operations

- **CI gates:** SAST, dependency scan, secret scan, container image scan, RLS isolation tests.
- **Testing:** authorization matrix tests per role; negative tests for cross-tenant access.
- **Monitoring:** alerts on auth failures, permission denials spikes, unusual tenant access,
  RLS-bypass attempts, credential use anomalies.
- **Incident response:** defined runbooks for credential compromise, tenant data exposure, and
  broker/queue compromise.
- **Reviews:** periodic access reviews; least-privilege recertification for Admin/Manager.
