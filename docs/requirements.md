# Enterprise Inquiry Management System — Requirements Specification

> **Phase:** 1 — System Architecture & Technical Planning
> **Document status:** Draft for review
> **Version:** 1.0
> **Audience:** Product Owner, Engineering, QA, DevOps, Security

---

## 1. Purpose & Scope

This document defines the **functional** and **non-functional** requirements for the Enterprise
Inquiry Management System (IMS) — a multi-tenant platform that centralizes customer inquiries,
service tickets, agent routing, SLA tracking, escalation, communication, notifications, reporting
and audit across multiple tenant organizations.

The system is delivered as a **Modular Monolith** built on Django + Django REST Framework, with a
React/TypeScript SPA frontend, PostgreSQL, Redis, Celery and RabbitMQ, containerized with Docker.

**In scope (Phase 1):** architecture, requirement analysis, data model, API contract, security design,
roadmap. **Out of scope (Phase 1):** application code, infrastructure provisioning, UI implementation.

---

## 2. Domain Overview

An **inquiry** is any customer-initiated request (question, complaint, service request, incident).
An inquiry may be treated as a **ticket** once it enters the resolution workflow. The lifecycle spans
intake → classification → routing → handling → escalation → resolution → closure → reporting.

### 2.1 Core Concepts

| Concept | Description |
|---|---|
| Tenant (Organization) | An isolated customer company/workspace using the platform. All business data is tenant-scoped. |
| Customer | An end-user (contact) belonging to a tenant who raises inquiries. |
| Inquiry / Ticket | A request with status, priority, category, SLA, assignee and history. |
| Agent | A support staff member who handles tickets. |
| Team / Group | A collection of agents (e.g., Tier-1, Billing) used for routing. |
| SLA Policy | Defines response/resolution targets based on priority/business calendar. |
| Escalation Rule | Conditions + actions that move a ticket up a tier or notify managers. |
| Notification | Outbound message (email/SMS/in-app/webhook) triggered by events. |

---

## 3. Functional Requirements

Each requirement carries an ID, a description, priority (**M**ust / **S**hould / **C**ould) and
acceptance criteria summary.

### 3.1 Multi-Tenancy (FR-TEN)

| ID | Requirement | Priority |
|---|---|---|
| FR-TEN-01 | The system shall support multiple tenant organizations on shared infrastructure with strict logical data isolation. | M |
| FR-TEN-02 | Every tenant-scoped record shall carry a `tenant_id` discriminator enforced at the data-access layer and by database Row-Level Security (RLS). | M |
| FR-TEN-03 | Tenant onboarding/offboarding (create, suspend, delete) shall be manageable by System Administrators without downtime. | M |
| FR-TEN-04 | Users may belong to more than one tenant, with **per-tenant** role assignments. | S |
| FR-TEN-05 | The system shall support per-tenant configuration (branding, SLA defaults, business hours, notification templates). | S |
| FR-TEN-06 | The system shall support future migration of a large tenant to a dedicated schema/database without application rewrites. | C |

**Acceptance:** any cross-tenant query without valid tenant context returns zero rows; isolation is
verified by automated tests and RLS policies.

### 3.2 Customer Management (FR-CUS)

| ID | Requirement | Priority |
|---|---|---|
| FR-CUS-01 | CRUD for customers/contacts (name, email, phone, company, tags, custom fields). | M |
| FR-CUS-02 | Customers may be organized into companies/accounts with multiple contacts. | S |
| FR-CUS-03 | The system shall maintain a chronological communication/interaction history per customer. | M |
| FR-CUS-04 | Support merge/deduplication of duplicate customer records. | C |
| FR-CUS-05 | Support custom fields (JSONB) per tenant for extensibility. | S |

### 3.3 Inquiry & Ticket Management (FR-INK)

| ID | Requirement | Priority |
|---|---|---|
| FR-INK-01 | Create inquiries via agent UI, REST API, email intake, and (later) web form. | M |
| FR-INK-02 | Tickets shall have a lifecycle state machine: New → Open → In Progress → Pending → Resolved → Closed → Reopened. | M |
| FR-INK-03 | Tickets shall support priority (Low/Medium/High/Urgent), category, sub-category, tags, and custom fields. | M |
| FR-INK-04 | Full immutable activity/timeline per ticket (status changes, comments, assignments, SLA events). | M |
| FR-INK-05 | Support public replies (customer-visible) vs internal notes. | M |
| FR-INK-06 | Support attachments on tickets and comments (object storage). | S |
| FR-INK-07 | Support linking/merging related tickets (parent/child, duplicates). | C |
| FR-INK-08 | Support bulk operations (assign, status change, tag) for agents/managers. | S |
| FR-INK-09 | Full-text search across tickets, comments, and customers. | M |

### 3.4 Role-Based Access Control (FR-RBAC)

| ID | Requirement | Priority |
|---|---|---|
| FR-RBAC-01 | Support the five roles: Customer, Support Agent, Team Leader, Manager, System Administrator. | M |
| FR-RBAC-02 | Enforce permissions at API level (role + object-level) and in the UI. | M |
| FR-RBAC-03 | Permissions shall be granular (resource × action) and configurable per role. | M |
| FR-RBAC-04 | Customers shall only see their own inquiries; agents only their tenant/queue scope; leaders their team; managers their tenant; admins the platform. | M |
| FR-RBAC-05 | All permission checks shall be deny-by-default. | M |
| FR-RBAC-06 | Support optional custom roles per tenant. | C |

### 3.5 Agent Assignment & Routing (FR-ROU)

| ID | Requirement | Priority |
|---|---|---|
| FR-ROU-01 | Support manual assignment and automatic routing. | M |
| FR-ROU-02 | Routing strategies: round-robin, least-loaded, skill-based, queue/group-based, sticky (last handler). | M |
| FR-ROU-03 | Agents shall have skills, capacity limits, working hours and availability states. | M |
| FR-ROU-04 | Support reassignment, handover and bulk re-routing on agent absence. | S |
| FR-ROU-05 | Routing decisions shall be logged (which rule, why, to whom). | M |

### 3.6 SLA Management (FR-SLA)

| ID | Requirement | Priority |
|---|---|---|
| FR-SLA-01 | Define SLA policies by priority/category with response and resolution targets. | M |
| FR-SLA-02 | SLA targets shall honor business-hours calendars (per tenant, timezone-aware). | M |
| FR-SLA-03 | The system shall compute due times and track first-response/resolution breach. | M |
| FR-SLA-04 | SLA states: On Track, At Risk (configurable % threshold), Breached, Paused (waiting on customer). | M |
| FR-SLA-05 | SLA timers shall pause/resume on defined states (e.g., Pending Customer). | M |
| FR-SLA-06 | SLA events shall feed escalation and reporting. | M |

### 3.7 Escalation Workflows (FR-ESC)

| ID | Requirement | Priority |
|---|---|---|
| FR-ESC-01 | Configurable escalation rules (condition + action) per tenant. | M |
| FR-ESC-02 | Trigger escalation on SLA breach, priority change, inactivity, or manual action. | M |
| FR-ESC-03 | Escalation actions: reassign to tier, notify leader/manager, raise priority, apply tag. | M |
| FR-ESC-04 | Multi-level (tiered) escalations with time-based chaining. | S |
| FR-ESC-05 | All escalation executions shall be auditable and reversible where applicable. | M |

### 3.8 Customer Communication (FR-COM)

| ID | Requirement | Priority |
|---|---|---|
| FR-COM-01 | Threaded conversation per ticket across channels (email, portal, API). | M |
| FR-COM-02 | Inbound email → ticket/reply ingestion with ticket matching (via reply token). | S |
| FR-COM-03 | Outbound replies send via configured channel and log delivery status. | M |
| FR-COM-04 | Preserve message integrity (no edits to sent messages; corrections are new messages). | M |
| FR-COM-05 | Support templated replies with variable substitution. | S |

### 3.9 Notification System (FR-NOT)

| ID | Requirement | Priority |
|---|---|---|
| FR-NOT-01 | Event-driven notifications (assignment, reply, SLA at-risk/breach, escalation, status change). | M |
| FR-NOT-02 | Channels: in-app, email (M), SMS/Webhook (S), Slack/Teams (C). | M |
| FR-NOT-03 | Per-user notification preferences and quiet hours. | S |
| FR-NOT-04 | Templated, localized, tenant-branded messages. | S |
| FR-NOT-05 | Delivery status tracking with retry on failure. | M |
| FR-NOT-06 | Digest/batched notifications for non-urgent events. | C |

### 3.10 Reporting & Analytics (FR-RPT)

| ID | Requirement | Priority |
|---|---|---|
| FR-RPT-01 | Operational dashboards: open/backlog, SLA compliance, first-response/resolution times. | M |
| FR-RPT-02 | Agent/team performance metrics (volume, resolution rate, CSAT-ready hooks). | M |
| FR-RPT-03 | Trend/time-series reporting over configurable ranges. | M |
| FR-RPT-04 | Export to CSV/Excel; scheduled report delivery. | S |
| FR-RPT-05 | Tenant-scoped metrics; platform-wide metrics for System Admins. | M |
| FR-RPT-06 | Analytics shall not degrade transactional performance (read replicas / materialized views). | M |

### 3.11 Audit Logging (FR-AUD)

| ID | Requirement | Priority |
|---|---|---|
| FR-AUD-01 | Immutable audit log of all security-relevant and data-changing actions. | M |
| FR-AUD-02 | Log actor, tenant, action, target, before/after diff (where applicable), IP, timestamp. | M |
| FR-AUD-03 | Audit records shall be append-only and tamper-evident. | M |
| FR-AUD-04 | Audit logs shall be queryable by admins and exportable for compliance. | M |
| FR-AUD-05 | Retention policy configurable per tenant/compliance regime. | S |

---

## 4. User Roles & Permission Matrix (summary)

| Capability | Customer | Support Agent | Team Leader | Manager | Sys Admin |
|---|:--:|:--:|:--:|:--:|:--:|
| Create own inquiry | ✅ | ✅ | ✅ | ✅ | ✅ |
| View own inquiries | ✅ | ✅ | ✅ | ✅ | ✅ |
| View tenant/queue inquiries | — | ✅ | ✅ | ✅ | ✅ |
| Reply to inquiry | ✅ | ✅ | ✅ | ✅ | ✅ |
| Change status/priority | — | ✅ | ✅ | ✅ | ✅ |
| Assign/reassign agents | — | limited | ✅ | ✅ | ✅ |
| Configure SLA policies | — | — | — | ✅ | ✅ |
| Configure escalation rules | — | — | ✅ | ✅ | ✅ |
| View reports | own | own/queue | team | tenant | platform |
| Manage users & roles | — | — | team | tenant | platform |
| Manage tenants | — | — | — | — | ✅ |
| View audit logs | — | — | team | tenant | platform |

> Full RBAC matrix is defined in `security-design.md`.

---

## 5. Non-Functional Requirements

### 5.1 Performance & Scalability (NFR-PERF)

| ID | Requirement | Target |
|---|---|---|
| NFR-PERF-01 | API p95 latency for read endpoints | < 300 ms |
| NFR-PERF-02 | API p95 latency for write endpoints | < 500 ms |
| NFR-PERF-03 | Support concurrent active agents | ≥ 1,000 per deployment |
| NFR-PERF-04 | Ticket list queries with filters/pagination | p95 < 500 ms at 1M+ tickets |
| NFR-PERF-05 | Horizontal scaling of API + workers | stateless app tier |
| NFR-PERF-06 | Async processing for notifications/SLA/reports | no blocking on request path |

### 5.2 Availability & Reliability (NFR-AVL)

| ID | Requirement | Target |
|---|---|---|
| NFR-AVL-01 | Service availability (excluding planned maintenance) | ≥ 99.9% |
| NFR-AVL-02 | Zero data loss for committed transactions | RPO = 0 |
| NFR-AVL-03 | Recovery time objective | RTO ≤ 1 hour |
| NFR-AVL-04 | Graceful degradation (reporting down ≠ core down) | required |
| NFR-AVL-05 | Idempotent message handling & at-least-once delivery with dedupe | required |

### 5.3 Security & Compliance (NFR-SEC)

| ID | Requirement |
|---|---|
| NFR-SEC-01 | Strict tenant isolation (RLS + application-level guards). |
| NFR-SEC-02 | Encryption in transit (TLS 1.2+) and at rest. |
| NFR-SEC-03 | OWASP Top 10 mitigations; secure by default. |
| NFR-SEC-04 | Auditability of all privileged actions. |
| NFR-SEC-05 | Secrets stored outside source control; rotatable. |
| NFR-SEC-06 | GDPR/CCPA-ready: data export & erasure per data subject (within tenant scope). |

### 5.4 Maintainability & Quality (NFR-MNT)

| ID | Requirement |
|---|---|
| NFR-MNT-01 | Modular monolith with bounded contexts and explicit module interfaces. |
| NFR-MNT-02 | ≥ 80% unit test coverage on domain logic; contract tests on API. |
| NFR-MNT-03 | Static analysis, formatting and type checking enforced in CI. |
| NFR-MNT-04 | Database migrations are versioned, reversible, and CI-tested. |
| NFR-MNT-05 | Twelve-factor configuration; no environment-specific code. |

### 5.5 Observability (NFR-OBS)

| ID | Requirement |
|---|---|
| NFR-OBS-01 | Structured JSON logging with correlation/request IDs. |
| NFR-OBS-02 | Metrics (RED: rate/errors/duration) per endpoint and per Celery task. |
| NFR-OBS-03 | Distributed tracing across API → worker → integrations. |
| NFR-OBS-04 | Health/liveness/readiness endpoints for all services. |
| NFR-OBS-05 | Alerting on SLA/queue/error-rate thresholds. |

### 5.6 Usability & Accessibility (NFR-UX)

| ID | Requirement |
|---|---|
| NFR-UX-01 | Responsive SPA (desktop-first, tablet-capable). |
| NFR-UX-02 | WCAG 2.1 AA for core flows. |
| NFR-UX-03 | Internationalization-ready (i18n) and timezone-aware everywhere. |

### 5.7 Localization & Data (NFR-LOC)

| ID | Requirement |
|---|---|
| NFR-LOC-01 | Multi-timezone support with per-tenant default timezone. |
| NFR-LOC-02 | Unicode (UTF-8) end-to-end, including Myanmar/Burmese text. |
| NFR-LOC-03 | Business calendars honoring weekends/holidays per tenant. |

---

## 6. Assumptions

1. **Deployment model:** single-region containerized deployment initially; multi-region is a future option.
2. **Tenancy:** shared database, shared schema with `tenant_id` + PostgreSQL RLS; large tenants may later move to schema-per-tenant.
3. **Authentication:** email/password + JWT for the SPA; SSO (SAML/OIDC) is a future enhancement.
4. **Scale:** ~10–500 tenants, each 5–500 agents; total tickets in the 1M–100M range over time.
5. **Email intake** is required in later phases; Phase 1 designs the extension point only.
6. **File storage** uses S3-compatible object storage (MinIO locally).
7. **Compliance:** GDPR-style data subject rights are in scope; specific certifications (ISO/SOC2) are future work.
8. **Team:** small-to-mid agile team; a modular monolith is chosen over microservices to control operational cost.
9. **Frontend** consumes versioned REST APIs only (no server-rendered coupling).
10. **Notifications** begin with in-app + email; SMS/Slack are pluggable providers.

---

## 7. Constraints

- Must use the mandated stack: Python, Django, DRF, PostgreSQL, Redis, Celery, RabbitMQ, React, TypeScript, Docker.
- **No microservices** — a modular monolith is mandatory for this phase.
- No application code in Phase 1.

---

## 8. Out of Scope (Phase 1)

- Implementation of any module or API.
- Billing/metering, native mobile apps, AI auto-classification (noted as future extensions).
- Infrastructure-as-code, CI/CD pipeline implementation (planned in roadmap, not built here).

---

## 9. Traceability

| Requirement group | Owning module(s) | Covered in |
|---|---|---|
| FR-TEN | `tenants`, `core` | architecture, ERD, security |
| FR-CUS | `customers` | ERD, API |
| FR-INK | `inquiries` | ERD, API |
| FR-RBAC | `rbac`, `accounts` | security, API |
| FR-ROU | `routing` | architecture, ERD |
| FR-SLA | `sla` | architecture, ERD |
| FR-ESC | `workflows` | architecture, ERD |
| FR-COM | `communications` | ERD, API |
| FR-NOT | `notifications` | architecture, ERD |
| FR-RPT | `reporting` | architecture |
| FR-AUD | `audit` | security, ERD |
