# Enterprise Inquiry Management System — Architecture Decisions (ADRs)

> **Phase:** 1 — System Architecture & Technical Planning
> **Format:** Michael Nygard-style ADRs (Context · Decision · Alternatives · Consequences)
> **Status:** Proposed (pending Phase 1 approval)
> **Version:** 1.0

---

## ADR Index

| ADR | Title | Status |
|---|---|---|
| ADR-001 | Modular Monolith over Microservices | Accepted |
| ADR-002 | Multi-Tenancy: Shared Schema + PostgreSQL RLS | Accepted |
| ADR-003 | PostgreSQL as the Primary Datastore | Accepted |
| ADR-004 | RabbitMQ as the Celery Message Broker | Accepted |
| ADR-005 | Redis for Cache, Sessions, Channels & Locks | Accepted |
| ADR-006 | Async-First Processing with Celery (+ Beat) | Accepted |
| ADR-007 | REST + OpenAPI (over GraphQL) | Accepted |
| ADR-008 | JWT Authentication for the SPA | Accepted |
| ADR-009 | Transactional Outbox for Internal Events | Accepted |
| ADR-010 | React + TypeScript SPA Frontend | Accepted |
| ADR-011 | Docker-Based Container Deployment | Accepted |
| ADR-012 | SLA via Materialized Timer State + Periodic Sweep | Accepted |
| ADR-013 | Search: PostgreSQL FTS First, OpenSearch Later | Accepted |
| ADR-014 | RBAC + ABAC Hybrid Authorization | Accepted |

---

## ADR-001 — Modular Monolith over Microservices

**Context.** The system spans ~14 bounded contexts. A small-to-mid team must deliver enterprise
capability with limited operational budget. Microservices would multiply deployment, networking,
observability and data-consistency complexity.

**Decision.** Build a single deployable Django backend organized as strictly bounded modules with
explicit service interfaces and event-based communication across modules. Do **not** introduce
microservices now.

**Alternatives considered.**
- *Microservices per context* — rejected: operational overhead, distributed transactions, slower
  delivery for the current scale.
- *Unstructured monolith ("big ball of mud")* — rejected: no extraction path, poor maintainability.

**Consequences.**
- ✅ Fast delivery, single deploy unit, simple transactions, low ops cost.
- ✅ Clear extraction path: a module can later become a service behind the same interface/events.
- ⚠️ Disciplined module boundaries required (enforced by review + import-linting), else coupling creeps in.
- ⚠️ Whole app scales together until extraction; mitigated by stateless design and per-queue workers.

---

## ADR-002 — Multi-Tenancy: Shared Schema + PostgreSQL RLS

**Context.** Tenants must be isolated while keeping cost and operational complexity low. Options
range from shared-schema to database-per-tenant.

**Decision.** **Shared database, shared schema** with a mandatory `tenant_id` discriminator, enforced
by (a) a tenant-aware default manager, (b) request-scoped tenant context, and (c) **PostgreSQL Row
Level Security**. Design so a large tenant can later be moved to a dedicated schema/database.

**Alternatives considered.**
- *Database/schema per tenant* — strongest isolation but higher cost, complex migrations and
  connection management; deferred to a per-tenant upgrade path.
- *Application-only filtering* — rejected: single point of failure; one missed filter leaks data.

**Consequences.**
- ✅ Lowest cost, simple migrations, easy cross-tenant analytics for admins.
- ✅ RLS gives database-enforced isolation independent of application code.
- ⚠️ Requires careful indexing on `tenant_id`; noisy-neighbor risk mitigated by scaling/quotas.
- ⚠️ Cross-tenant admin operations must explicitly assume a privileged role (audited).

---

## ADR-003 — PostgreSQL as the Primary Datastore

**Context.** Need transactional integrity, flexible custom fields, search, and reporting from one
engine to minimize operational surface.

**Decision.** Use PostgreSQL 15+ for OLTP, JSONB custom fields, full-text search, materialized views,
and RLS.

**Alternatives considered.** MongoDB (rejected: weaker relational integrity for this domain),
Elasticsearch as primary (rejected: not a system of record).

**Consequences.**
- ✅ One engine covers transactional, analytic and search needs early on.
- ✅ RLS, JSONB, FTS, partitioning and materialized views are all built-in.
- ⚠️ At large scale, split heavy search to OpenSearch and analytics to replicas/warehouse (see roadmap).

---

## ADR-004 — RabbitMQ as the Celery Message Broker

**Context.** SLA timers and notifications are business-critical; message loss is unacceptable.

**Decision.** Use **RabbitMQ** as the Celery broker (durable queues, publisher confirms, per-message
acks, DLQs, routing). Redis remains for cache/sessions/Channels.

**Alternatives considered.**
- *Redis as broker* — simpler, but weaker durability/ack semantics and risk of message loss on
  restart; rejected for the reliability requirement (NFR-AVL-05).
- *Redis as both cache and broker* — conflates failure domains; rejected.

**Consequences.**
- ✅ Durable, at-least-once delivery with dead-letter handling and retries.
- ✅ Clear separation between broker (reliability) and cache (speed).
- ⚠️ Two infrastructure components to operate; accepted as warranted by reliability needs.

---

## ADR-005 — Redis for Cache, Sessions, Channels & Locks

**Context.** Need low-latency shared state for caching, realtime fan-out, and concurrency control.

**Decision.** Use Redis for cache-aside (hot reads), session store, Django Channels layer,
distributed locks, rate limiting and idempotency keys.

**Alternatives considered.** Memcached (no pub/sub/locks/data structures), DB-backed cache (too slow).

**Consequences.**
- ✅ Fast, versatile, well-supported by Django/Channels.
- ⚠️ Cache keys **must include `tenant_id`** to prevent cross-tenant cache leakage.
- ⚠️ Treated as ephemeral (never the system of record); persistence not relied upon.

---

## ADR-006 — Async-First Processing with Celery (+ Beat)

**Context.** Notifications, SLA evaluation, routing, reports and integrations are slow/IO-bound and
must not block requests.

**Decision.** Run all non-interactive work on Celery workers; use **Celery Beat** for periodic SLA
sweeps, digests and report schedules.

**Alternatives considered.** In-request side effects (rejected: latency/fragility), cron scripts
(rejected: no retries/observability).

**Consequences.**
- ✅ Meet latency NFRs; retries, backoff, DLQs, per-queue scaling.
- ⚠️ Requires idempotent task design and dedupe (at-least-once delivery).
- ⚠️ Beat must run single-instance (Redis lock guard).

---

## ADR-007 — REST + OpenAPI (over GraphQL)

**Context.** Multiple clients (SPA, portal, integrations) need a stable, cacheable, well-tooled API.

**Decision.** REST with DRF, URL-path versioning and an OpenAPI 3 contract used for docs and
TypeScript client/type generation.

**Alternatives considered.** GraphQL (rejected for now: complexity, caching/authz overhead for this
mostly CRUD+workflow domain); gRPC (poor browser fit for the SPA).

**Consequences.**
- ✅ Familiar, cacheable, tooling-rich; type-safe clients via generated types.
- ⚠️ Over/under-fetching possible; mitigated with sparse fieldsets and purpose-built endpoints.

---

## ADR-008 — JWT Authentication for the SPA

**Context.** The React SPA and machine clients need stateless, scalable auth with tenant/role claims.

**Decision.** Short-lived JWT access tokens (~15 min) + rotating refresh tokens with reuse detection;
MFA for privileged roles; scoped API tokens for M2M.

**Alternatives considered.** Server sessions only (workable for web but poor for API/SPA scaling),
opaque tokens (more DB lookups).

**Consequences.**
- ✅ Stateless, horizontally scalable, carries tenant/role context.
- ⚠️ Refresh rotation/revocation via Redis; short access TTL limits blast radius.
- ⚠️ Tenant/role claims must be re-validated server-side (never trust client-provided scopes).

---

## ADR-009 — Transactional Outbox for Internal Events

**Context.** Side effects (notify, escalate, index) must be reliable and must not break business
transactions if the broker is briefly unavailable.

**Decision.** Write domain events to an `outbox_event` table **in the same transaction** as the state
change; a dispatcher publishes them to RabbitMQ; handlers consume idempotently.

**Alternatives considered.** Publish directly to broker inside the request (rejected: dual-write
inconsistency), DB triggers (rejected: hidden logic).

**Consequences.**
- ✅ Atomic state+event, at-least-once delivery, replayability.
- ⚠️ Handlers must be idempotent; outbox needs a sweep/retention policy.

---

## ADR-010 — React + TypeScript SPA Frontend

**Context.** Rich, interactive agent/manager UI (ticket grids, dashboards, RBAC-aware views) needs
strong typing against a large API surface.

**Decision.** React SPA in TypeScript; API types generated from the OpenAPI schema.

**Alternatives considered.** Server-rendered Django templates (weaker interactivity for realtime
dashboards), plain JS (poor safety at scale).

**Consequences.**
- ✅ Type safety, component reuse, realtime via WebSocket, contract-synced types.
- ⚠️ Needs a build/CI pipeline and client-state discipline; CORS/CSRF handled explicitly.

---

## ADR-011 — Docker-Based Container Deployment

**Context.** Need reproducibility across dev/CI/prod and independent scaling of app/workers.

**Decision.** Containerize every component (web, worker, beat, redis, rabbitmq, postgres, minio,
nginx) and orchestrate via Compose (dev) / orchestrator (prod).

**Alternatives considered.** Bare-metal/venv deploys (rejected: drift, poor scaling).

**Consequences.**
- ✅ Environment parity, isolation, easy horizontal scaling.
- ⚠️ Requires image hygiene (small, non-root, scanned) and secret injection discipline.

---

## ADR-012 — SLA via Materialized Timer State + Periodic Sweep

**Context.** SLA must be precise, timezone/business-hours aware, and cheap to query at scale.

**Decision.** Compute due times on ticket creation and store them in `ticket_sla`; a Celery Beat
sweep periodically re-evaluates states (on_track/at_risk/breached) and emits breach events. Pause/
resume adjusts accumulated time.

**Alternatives considered.** Compute-on-read (rejected: expensive, inconsistent), per-ticket timers
alone (rejected: fragile at scale).

**Consequences.**
- ✅ O(1) reads for SLA state; precise, auditable; feeds escalation and reporting.
- ⚠️ Sweep interval bounds detection latency (tunable); must handle large volumes efficiently.

---

## ADR-013 — Search: PostgreSQL FTS First, OpenSearch Later

**Context.** Full-text search across tickets/comments/customers is required; avoid premature infra.

**Decision.** Start with PostgreSQL full-text search (GIN + `tsvector`) scoped by tenant; introduce
OpenSearch behind the `integrations`/search abstraction only when scale demands it.

**Alternatives considered.** Elasticsearch/OpenSearch from day one (rejected: operational cost early).

**Consequences.**
- ✅ No extra infrastructure early; consistent with the system of record.
- ⚠️ FTS may underperform at very large corpora; migration path documented and abstracted.

---

## ADR-014 — RBAC + ABAC Hybrid Authorization

**Context.** Five roles with data scopes from "own" to "platform" plus object-level ownership.

**Decision.** Combine **RBAC** (role→permission catalogue per tenant) with **ABAC/scoping** (data
visibility by relationship: own/team/tenant/platform) and object-level checks, all deny-by-default,
redundantly enforced at API, service and data (RLS) layers.

**Alternatives considered.** Pure RBAC (too coarse for "own vs team vs tenant"), pure ABAC (hard to
manage). 

**Consequences.**
- ✅ Expressive, auditable authorization matching enterprise expectations.
- ⚠️ Policy complexity; mitigated by a central policy module and an automated permission-matrix test suite.

---

## Technical Risks

| ID | Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|---|
| R-01 | **Cross-tenant data leakage** via missed filter | Medium | Critical | RLS + tenant manager + deny-by-default + automated isolation tests |
| R-02 | **SLA timer inaccuracy** (TZ, business hours, pauses) | Medium | High | Store materialized timers; unit-test calendar math; monotonic accumulated time |
| R-03 | **Broker/worker backlog** delays notifications | Medium | High | Durable RabbitMQ, autoscale workers, DLQ + alerting on queue depth |
| R-04 | **At-least-once duplication** (notifications/escalations) | Medium | Medium | Idempotency keys + dedupe; idempotent handlers |
| R-05 | **Reporting load degrades OLTP** | Medium | High | Read replicas, materialized views, async export, query budgets |
| R-06 | **Noisy-neighbor tenant** at scale | Medium | Medium | Per-tenant quotas/rate limits; partitioning; tenant migration path |
| R-07 | **Schema migrations with multi-tenancy** | Medium | High | CI-tested reversible migrations; RLS-aware DDL; backward-compatible changes |
| R-08 | **Realtime channel scaling** (Channels/WebSocket) | Low | Medium | Redis-backed channel layer; horizontal consumers; fallback polling |
| R-09 | **Full-text/search performance** at 10M+ rows | Medium | Medium | FTS + GIN now; OpenSearch split path; partitioning/archival |
| R-10 | **Module coupling creep** in the monolith | Medium | Medium | Import-linting, interface-first review, event-based decoupling |
| R-11 | **Auth/token misconfig** (JWT scopes, rotation) | Low | High | Short TTL, rotation+reuse detection, server-side revalidation, security tests |
| R-12 | **Operational complexity** (many containers) | Medium | Medium | Compose for dev; orchestration + IaC; health checks; runbooks |
| R-13 | **Third-party channel failures** (email/SMS/webhook) | Medium | Medium | Retries with backoff, circuit breakers, delivery-status tracking |
| R-14 | **PII / compliance gaps** | Low | High | Encryption, retention/erasure tooling, audit trail, access reviews |

---

## Assumptions Carried Into Design

1. Single-region initial deployment; multi-region is future work.
2. Shared-schema tenancy with an upgrade path to schema/database isolation for large tenants.
3. Small-to-mid team; operational simplicity prioritized over theoretical scale.
4. Email/portal intake in scope for later phases; Phase 1 designs extension points only.
5. S3-compatible object storage for attachments.
6. GDPR-style data-subject rights in scope; formal certifications are future work.
