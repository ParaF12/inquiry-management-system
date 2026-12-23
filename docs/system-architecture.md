# Enterprise Inquiry Management System — System Architecture

> **Phase:** 1 — System Architecture & Technical Planning
> **Style:** Modular Monolith (mandatory), horizontally scalable, tenant-isolated
> **Version:** 1.0

---

## 1. Architecture Principles

1. **Modular Monolith, not microservices.** One deployable backend unit with strict internal
   module boundaries (bounded contexts). Modules expose explicit interfaces and never reach into
   another module's internals. This gives microservice-like separation with monolith-level
   simplicity — and a clean extraction path if a module ever needs to be split out.
2. **Tenant-first data access.** Every query is tenant-scoped by default; isolation is enforced in
   three layers (application manager, ORM guard, PostgreSQL RLS).
3. **Layered, dependency-inward design.** API → Application (services) → Domain → Infrastructure.
   Domain logic must not depend on HTTP frameworks.
4. **Async by default for slow work.** Notifications, SLA timers, report generation, integrations
   run on Celery workers, never on the request path.
5. **Event-driven within the monolith.** Modules communicate via an internal event bus
   (transactional outbox → Celery/RabbitMQ) to decouple side effects.
6. **Stateless app tier.** Sessions/cache/queue state live in Redis/RabbitMQ so the API scales
   horizontally behind a load balancer.
7. **Design for evolution.** Schema-per-tenant, read replicas, search cluster and module extraction
   are all documented upgrade paths.

---

## 2. High-Level System Architecture

```mermaid
flowchart TB
    subgraph Clients["Client Layer"]
        SPA["React + TypeScript SPA<br/>(Agents, Leaders, Managers, Admins)"]
        PORTAL["Customer Portal<br/>(React, later phase)"]
        EMAIL["Inbound Email<br/>(Customer Channel)"]
        EXT["External Systems<br/>(Webhooks / REST API)"]
    end

    subgraph Edge["Edge / Ingress"]
        LB["Reverse Proxy / Load Balancer<br/>(Nginx / Traefik + TLS)"]
    end

    subgraph App["Application Layer — Modular Monolith (Django + DRF)"]
        API["API Gateway Layer<br/>DRF · Versioning · Auth · Throttling"]
        subgraph Modules["Domain Modules (bounded contexts)"]
            M_CORE["core"]
            M_TEN["tenants"]
            M_ACC["accounts"]
            M_RBAC["rbac"]
            M_CUS["customers"]
            M_INK["inquiries"]
            M_ROU["routing"]
            M_SLA["sla"]
            M_WF["workflows"]
            M_COM["communications"]
            M_NOT["notifications"]
            M_RPT["reporting"]
            M_AUD["audit"]
            M_INT["integrations"]
        end
        BUS["Internal Event Bus<br/>(Transactional Outbox → Broker)"]
        CH["Realtime Gateway<br/>(Django Channels / WebSocket)"]
    end

    subgraph Workers["Asynchronous Layer (Celery)"]
        W_NOTIF["Notification Worker"]
        W_SLA["SLA / Timer Worker<br/>(Celery Beat)"]
        W_ROUTE["Routing Worker"]
        W_RPT["Reporting Worker"]
        W_INT["Integration Worker"]
    end

    subgraph Broker["Messaging / Cache"]
        RMQ["RabbitMQ<br/>(Celery broker, durable)"]
        REDIS["Redis<br/>(cache · sessions · Channels layer · locks · rate-limit)"]
    end

    subgraph Data["Data Layer"]
        PG[("PostgreSQL<br/>Primary (writes)")]
        PG_R[("PostgreSQL<br/>Read Replica (reports)")]
        S3[("Object Storage<br/>S3 / MinIO (attachments)")]
        SRCH[("Search Index<br/>PostgreSQL FTS → OpenSearch (later)")]
    end

    subgraph Obs["Observability"]
        LOG["Structured Logs"]
        MET["Metrics (Prometheus)"]
        TRC["Tracing"]
    end

    SPA --> LB
    PORTAL --> LB
    EMAIL --> LB
    EXT --> LB
    LB --> API
    API --> Modules
    API --> CH
    Modules --> BUS
    BUS --> RMQ
    RMQ --> Workers
    Workers --> PG
    Workers --> S3
    Workers --> RMQ
    Workers --> REDIS
    API --> PG
    API --> PG_R
    API --> REDIS
    API --> S3
    Modules --> SRCH
    App --> Obs
    Workers --> Obs
    CH --> REDIS
    CH --> SPA
```

### 2.1 Request flow (synchronous)

`Client → LB → DRF API → Auth/Tenant middleware → Permission check → Domain service → ORM (RLS) → Response`.
Side effects (notifications, SLA re-evaluation, audit events) are pushed to the **outbox** and
committed atomically with the transaction, then dispatched asynchronously.

### 2.2 Event flow (asynchronous)

`Domain service writes outbox row → transaction commits → dispatcher publishes to RabbitMQ →
Celery worker consumes → handler updates state / sends notifications → audit`.

---

## 3. Layered Design (within the monolith)

| Layer | Responsibility | Examples |
|---|---|---|
| **API / Presentation** | HTTP contract, serialization, auth, throttling, versioning | DRF ViewSets, serializers, routers |
| **Application / Services** | Use-case orchestration, transactions, events | `TicketService.assign()`, `SlaService.evaluate()` |
| **Domain** | Business rules, state machines, invariants | Ticket lifecycle, SLA calculation, routing strategies |
| **Infrastructure** | Persistence, brokers, external adapters | ORM models, repositories, email/SMS providers |

Dependencies point **inward**: API → Application → Domain ← Infrastructure. Domain has no knowledge
of DRF, Celery, or HTTP.

---

## 4. Multi-Tenancy Strategy

**Chosen: shared database, shared schema, `tenant_id` discriminator + PostgreSQL Row-Level Security.**
(Full rationale in ADR-002.)

- `tenant_id` is present on every tenant-scoped table and indexed (often as the leading column of
  composite indexes).
- A **tenant context** is resolved per request from JWT claim / authenticated user and set on the
  DB session (`SET app.current_tenant`); RLS policies filter all rows automatically.
- A **custom default manager** (`TenantAwareManager`) injects `tenant_id` filters as a second line
  of defense.
- Cross-tenant access is impossible by default and covered by automated isolation tests.
- **Evolution path:** large tenants can be migrated to a dedicated schema (`django-tenants` style)
  or dedicated database without changing domain code, because all access goes through the tenant
  manager/repository layer.

---

## 5. Module Map (Bounded Contexts)

| Module | Purpose | Key dependencies |
|---|---|---|
| `core` | Base models, mixins, tenant context, outbox, common utilities, pagination | — |
| `tenants` | Tenant lifecycle, settings, domains, plans | core |
| `accounts` | Custom user, auth, profiles, membership (user↔tenant) | tenants, core |
| `rbac` | Roles, permissions, scopes, policy checks | accounts, tenants |
| `customers` | Customers/contacts/companies, merge, custom fields | tenants, core |
| `inquiries` | Ticket/inquiry core, lifecycle, comments, attachments, timeline | customers, routing, sla, core |
| `routing` | Agents, teams, skills, queues, routing strategies | accounts, inquiries |
| `sla` | SLA policies, calendars, timers, breach tracking | inquiries, tenants |
| `workflows` | Escalation rules, state transitions, automation | inquiries, sla, notifications |
| `communications` | Message threads, channels, inbound/outbound email | inquiries, customers |
| `notifications` | Event→notification mapping, templates, delivery, preferences | workflows, accounts |
| `reporting` | Aggregations, dashboards, materialized views, exports | inquiries, sla, routing |
| `audit` | Immutable audit log, activity trail, retention | core, accounts |
| `integrations` | External adapters, webhooks, inbound email gateway | notifications, core |

> Cross-module *writes* are not allowed. A module may **read** another module only through its
> published service/interface, and reacts to others' events via the internal event bus.

---

## 6. Technology Justifications

### 6.1 Python
Mature, highly productive, excellent ecosystem for web/backend and data work; strong typing support
(typing + mypy) for maintainability; large talent pool; central to the mandated stack.

### 6.2 Django (Modular Monolith)
Batteries-included: ORM, migrations, auth, admin, security defaults, i18n. Its **app** concept maps
naturally to bounded contexts, enabling a clean modular monolith without extra frameworks. Admin is
a fast, low-cost internal back office. Mature, stable, enterprise-proven.

### 6.3 Django REST Framework (DRF)
Industry-standard API layer: serializers, ViewSets, routers, authentication, throttling,
permissions, versioning. Enables a consistent, contract-first REST API for the SPA and integrations.
Supports browsable API for developer onboarding.

### 6.4 PostgreSQL
**Selected for:** ACID transactions, mature concurrency (MVCC), rich indexing (GIN/GiST, partial,
composite), native **JSONB** for custom fields, **full-text search**, **materialized views** for
reporting, **row-level security** for multi-tenant isolation, and table **partitioning** for large
ticket/audit tables. A single engine covers OLTP, light analytics and search, reducing operational
surface until scale demands splitting.

### 6.5 Redis
In-memory store used for: **cache** (hot reads: SLA policies, permissions), **session store**,
**Django Channels layer** (WebSocket fan-out), **distributed locks** (routing/SLA race protection),
**rate limiting** and **idempotency keys**. Very fast, simple ops, well-supported by Django.

### 6.6 Celery
De-facto distributed task queue for Python. Handles notifications, SLA timers (Celery Beat),
report generation, inbound email processing, webhooks and retries with backoff. Keeps slow/IO-bound
work off the request path (NFR-PERF-06). Supports scheduled (beat), chained and periodic tasks.

### 6.7 RabbitMQ (Celery broker)
**Selected over Redis-as-broker** because enterprise messaging needs **durable queues, publisher
confirms, per-message acknowledgement, dead-letter queues and routing** — critical for reliable SLA
and notification delivery (NFR-AVL-05). Redis remains for cache/Channels/locks; broker duties are
separated for reliability and clear failure domains.

### 6.8 React + TypeScript
Component-based SPA with a large ecosystem; **TypeScript** provides compile-time safety across a
large, API-driven UI (ticket grids, dashboards, RBAC-aware views), reducing runtime defects and
improving refactoring safety. Types are generated from the OpenAPI schema to keep frontend/backend
contracts in sync.

### 6.9 Docker
Reproducible, parity environments (dev/CI/prod); containerized services (API, worker, beat, Redis,
RabbitMQ, Postgres, MinIO, Nginx) orchestrated together. Portable, scalable, and the standard
substrate for horizontal scaling.

### 6.10 Supporting choices
- **Object storage (S3/MinIO)** for attachments — offloads binary data from Postgres.
- **OpenAPI 3** schema as the API contract → client/type generation and docs.
- **django-guardian** (or custom) for object-level permissions alongside DRF.
- **OpenSearch** is a *future* option if Postgres FTS becomes insufficient at scale.

---

## 7. Scalability & Evolution Path

| Stage | Trigger | Action |
|---|---|---|
| 1. Vertical + caching | initial load | Redis cache, DB indexes, connection pooling (PgBouncer) |
| 2. Horizontal app tier | CPU saturation | scale stateless API containers behind LB |
| 3. Worker scaling | queue backlog | scale Celery worker pools per queue |
| 4. Read replica | reporting load | route analytics to read replica; materialized views |
| 5. Partitioning | 10M+ tickets/audit rows | partition by tenant/time; archive cold data |
| 6. Search split | FTS limits | introduce OpenSearch index via `integrations` |
| 7. Tenant isolation | very large tenant | migrate to dedicated schema/database |
| 8. Module extraction | team/scale need | extract a context (e.g., `notifications`) to a service behind the same interface |

Because modules communicate through events and interfaces, extraction (step 8) is incremental and
does not require a rewrite — the core reason a **modular monolith** was mandated over microservices.

---

## 8. Deployment Topology (Containerized)

```mermaid
flowchart LR
    subgraph Docker["Docker Compose / Orchestrator"]
        NX["nginx (TLS, static, proxy)"]
        AP["web (gunicorn + DRF)"]
        WK["worker (celery)"]
        BT["beat (celery beat)"]
        RD["redis"]
        RQ["rabbitmq"]
        DB[("postgres")]
        MN["minio (S3)"]
    end
    U["Users"] --> NX --> AP
    AP --> DB
    AP --> RD
    AP --> RQ
    WK --> RQ
    WK --> DB
    WK --> RD
    BT --> RQ
```

- **Stateless** `web` and `worker` containers scale independently.
- `beat` must run as a **single instance** (scheduler lock via Redis to be safe).
- Health checks per service; readiness gating in orchestrator.

---

## 9. Key Cross-Cutting Concerns

| Concern | Approach |
|---|---|
| Tenant isolation | RLS + tenant manager + JWT tenant context |
| Transactions | `ATOMIC_REQUESTS` at API layer; outbox pattern for events |
| Idempotency | idempotency keys (Redis) on write/consume paths |
| Concurrency control | `select_for_update` + Redis locks for routing/SLA races |
| Timezones | store UTC, render per-tenant TZ (NFR-LOC-01) |
| Caching | Redis, cache-aside with `tenant_id` in keys; versioned cache keys |
| Observability | structured logs + request IDs, Prometheus metrics, tracing |
| Errors | consistent error envelope, problem-details style |
