# Enterprise Inquiry Management System — Database ERD

> **Phase:** 1 — System Architecture & Technical Planning
> **Engine:** PostgreSQL 15+ · **PK type:** UUID (v4) unless noted · **Timestamps:** `created_at` / `updated_at` (UTC) on every table
> **Version:** 1.0

---

## 1. Modelling Conventions

- **UUID primary keys** for global uniqueness across tenants and future sharding/merge operations.
- **`tenant_id`** is present on every tenant-scoped table, is part of the primary access indexes, and
  is enforced by **Row-Level Security** (see `security-design.md`).
- **Soft delete** (`deleted_at`) on business entities to preserve audit/referential integrity.
- **Custom fields** use `JSONB` for per-tenant extensibility without schema migrations.
- **Enum-like states** are modeled as `varchar` + CHECK constraints (or PostgreSQL enums) to keep
  migrations simple; state values are documented per entity.
- **Append-only** tables (`audit_log`, `ticket_activity`, `outbox_event`) are never updated in place.
- Large tables (`ticket`, `ticket_comment`, `audit_log`, `notification`) are partition candidates
  (by `tenant_id` / `created_at`).

---

## 2. Diagram Index (by domain)

| # | Domain | Entities |
|---|---|---|
| 2.1 | Tenancy & Identity | tenant, user, membership, role, permission, role_permission, membership_role |
| 2.2 | Customers | company, customer, customer_tag |
| 2.3 | Inquiries / Ticketing | ticket, category, tag, ticket_tag, ticket_comment, attachment, ticket_activity |
| 2.4 | Routing | team, team_member, skill, agent_profile, agent_skill, queue, assignment |
| 2.5 | SLA | sla_policy, sla_target, business_calendar, business_hours, holiday, ticket_sla |
| 2.6 | Workflows / Escalation | escalation_rule, escalation_action, escalation_event |
| 2.7 | Communications | channel, conversation, message |
| 2.8 | Notifications | notification_template, notification, notification_preference |
| 2.9 | Reporting / Audit / Infra | report_schedule, audit_log, outbox_event |

---

## 2.1 Tenancy & Identity

```mermaid
erDiagram
    TENANT ||--o{ MEMBERSHIP : "has members"
    TENANT ||--o{ ROLE : "defines (tenant roles)"
    USER   ||--o{ MEMBERSHIP : "belongs to tenants"
    MEMBERSHIP ||--o{ MEMBERSHIP_ROLE : "assigned"
    ROLE   ||--o{ MEMBERSHIP_ROLE : "granted via"
    ROLE   ||--o{ ROLE_PERMISSION : "grants"
    PERMISSION ||--o{ ROLE_PERMISSION : "included in"

    TENANT {
        uuid id PK
        string name
        string slug UK
        string status "active|suspended|trial"
        string plan
        string timezone
        jsonb  settings
        datetime created_at
        datetime updated_at
    }
    USER {
        uuid id PK
        string email UK
        string password_hash
        string full_name
        bool   is_active
        bool   is_staff
        bool   is_mfa_enabled
        datetime last_login
        datetime created_at
    }
    MEMBERSHIP {
        uuid id PK
        uuid tenant_id FK
        uuid user_id FK
        string status "invited|active|disabled"
        datetime joined_at
    }
    ROLE {
        uuid id PK
        uuid tenant_id FK "NULL = system role"
        string code
        string name
        bool   is_system
    }
    PERMISSION {
        uuid id PK
        string code UK "resource.action"
        string resource
        string action
        string description
    }
    ROLE_PERMISSION {
        uuid id PK
        uuid role_id FK
        uuid permission_id FK
    }
    MEMBERSHIP_ROLE {
        uuid id PK
        uuid membership_id FK
        uuid role_id FK
    }
```

> `MEMBERSHIP` is the join between a **global** `USER` and a `TENANT`, enabling per-tenant roles
> (FR-TEN-04). Roles are either system-defined (`tenant_id = NULL`) or tenant-custom (FR-RBAC-06).

---

## 2.2 Customers

```mermaid
erDiagram
    TENANT ||--o{ COMPANY : "owns"
    TENANT ||--o{ CUSTOMER : "owns"
    COMPANY ||--o{ CUSTOMER : "contains"
    CUSTOMER ||--o{ CUSTOMER_TAG : "tagged"
    TAG ||--o{ CUSTOMER_TAG : "applied to"

    COMPANY {
        uuid id PK
        uuid tenant_id FK
        string name
        string domain
        jsonb  custom_fields
        datetime created_at
    }
    CUSTOMER {
        uuid id PK
        uuid tenant_id FK
        uuid company_id FK "nullable"
        string name
        string email
        string phone
        string type "customer|contact"
        string locale
        string timezone
        jsonb  custom_fields
        bool   is_active
        datetime created_at
    }
    CUSTOMER_TAG {
        uuid id PK
        uuid customer_id FK
        uuid tag_id FK
    }
    TAG {
        uuid id PK
        uuid tenant_id FK
        string name
        string color
    }
```

---

## 2.3 Inquiries / Ticketing

```mermaid
erDiagram
    TENANT ||--o{ TICKET : "owns"
    CUSTOMER ||--o{ TICKET : "raises"
    COMPANY  ||--o{ TICKET : "for"
    CATEGORY ||--o{ TICKET : "classifies"
    CATEGORY ||--o{ CATEGORY : "parent/child"
    TICKET   ||--o{ TICKET : "parent/child (merge/link)"
    MEMBERSHIP ||--o{ TICKET : "assignee"
    TEAM     ||--o{ TICKET : "queued to"
    TICKET   ||--o{ TICKET_COMMENT : "has"
    MEMBERSHIP ||--o{ TICKET_COMMENT : "authored"
    TICKET   ||--o{ ATTACHMENT : "has"
    TICKET_COMMENT ||--o{ ATTACHMENT : "has"
    TICKET   ||--o{ TICKET_TAG : "tagged"
    TAG      ||--o{ TICKET_TAG : "applied to"
    TICKET   ||--o{ TICKET_ACTIVITY : "history"
    MEMBERSHIP ||--o{ TICKET_ACTIVITY : "performed"

    TICKET {
        uuid id PK
        uuid tenant_id FK
        string number "human ref, unique per tenant"
        string subject
        text   description
        string status "new|open|in_progress|pending|resolved|closed|reopened"
        string priority "low|medium|high|urgent"
        uuid   category_id FK
        uuid   customer_id FK
        uuid   company_id FK
        uuid   assignee_id FK "membership"
        uuid   team_id FK
        uuid   created_by_id FK "membership"
        uuid   parent_ticket_id FK
        string channel "email|portal|api|agent"
        datetime first_response_at
        datetime resolved_at
        datetime closed_at
        datetime last_activity_at
        jsonb  custom_fields
        datetime created_at
        datetime updated_at
        datetime deleted_at
    }
    CATEGORY {
        uuid id PK
        uuid tenant_id FK
        uuid parent_id FK
        string name
        int    sort_order
    }
    TICKET_COMMENT {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid author_id FK "membership, NULL=system"
        text   body
        string visibility "public|internal"
        bool   is_system
        datetime created_at
    }
    ATTACHMENT {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid comment_id FK
        string file_name
        string storage_key
        string mime_type
        bigint size_bytes
        uuid uploaded_by_id FK
        datetime created_at
    }
    TICKET_TAG {
        uuid id PK
        uuid ticket_id FK
        uuid tag_id FK
    }
    TICKET_ACTIVITY {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid actor_id FK "nullable"
        string event_type
        string from_value
        string to_value
        jsonb  meta
        datetime created_at
    }
```

> `TICKET_ACTIVITY` is the **immutable timeline** (FR-INK-04); `TICKET_COMMENT` distinguishes public
> replies vs internal notes (FR-INK-05). `first_response_at` drives SLA first-response metrics.

---

## 2.4 Routing

```mermaid
erDiagram
    TENANT ||--o{ TEAM : "owns"
    MEMBERSHIP ||--o{ TEAM : "leads"
    TEAM ||--o{ TEAM_MEMBER : "has"
    MEMBERSHIP ||--o{ TEAM_MEMBER : "member"
    TENANT ||--o{ SKILL : "owns"
    MEMBERSHIP ||--|| AGENT_PROFILE : "profile"
    AGENT_PROFILE ||--o{ AGENT_SKILL : "has"
    SKILL ||--o{ AGENT_SKILL : "required by"
    TENANT ||--o{ QUEUE : "owns"
    TEAM ||--o{ QUEUE : "routes to"
    QUEUE ||--o{ ASSIGNMENT : "produces"
    TICKET ||--o{ ASSIGNMENT : "assigned via"
    MEMBERSHIP ||--o{ ASSIGNMENT : "assigned to"

    TEAM {
        uuid id PK
        uuid tenant_id FK
        string name
        uuid leader_id FK "membership"
        string description
    }
    TEAM_MEMBER {
        uuid id PK
        uuid team_id FK
        uuid membership_id FK
    }
    SKILL {
        uuid id PK
        uuid tenant_id FK
        string name
    }
    AGENT_PROFILE {
        uuid id PK
        uuid tenant_id FK
        uuid membership_id FK
        int  capacity "max concurrent"
        int  current_load
        string availability "available|busy|away|offline"
        string timezone
    }
    AGENT_SKILL {
        uuid id PK
        uuid agent_profile_id FK
        uuid skill_id FK
        int  level
    }
    QUEUE {
        uuid id PK
        uuid tenant_id FK
        string name
        uuid team_id FK
        string strategy "round_robin|least_loaded|skill|sticky"
        jsonb  rules
    }
    ASSIGNMENT {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid agent_id FK "membership"
        uuid assigned_by_id FK "nullable = auto"
        string strategy
        string reason
        datetime assigned_at
        datetime unassigned_at
    }
```

> `ASSIGNMENT` is **append-only history**, so routing decisions are auditable (FR-ROU-05). The
> current assignee is also denormalized on `TICKET.assignee_id` for fast list queries.

---

## 2.5 SLA

```mermaid
erDiagram
    TENANT ||--o{ SLA_POLICY : "owns"
    CATEGORY ||--o{ SLA_POLICY : "scoped to"
    SLA_POLICY ||--o{ SLA_TARGET : "defines"
    TENANT ||--o{ BUSINESS_CALENDAR : "owns"
    BUSINESS_CALENDAR ||--o{ BUSINESS_HOURS : "has"
    BUSINESS_CALENDAR ||--o{ HOLIDAY : "has"
    SLA_POLICY ||--o{ TICKET_SLA : "applied to"
    TICKET ||--|| TICKET_SLA : "tracked by"

    SLA_POLICY {
        uuid id PK
        uuid tenant_id FK
        string name
        string priority
        uuid   category_id FK "nullable"
        bool   is_active
    }
    SLA_TARGET {
        uuid id PK
        uuid policy_id FK
        string metric "first_response|resolution"
        int    target_minutes
        float  at_risk_pct "e.g. 0.8"
    }
    BUSINESS_CALENDAR {
        uuid id PK
        uuid tenant_id FK
        string name
        string timezone
        bool   is_default
    }
    BUSINESS_HOURS {
        uuid id PK
        uuid calendar_id FK
        int    weekday "0-6"
        time   start_time
        time   end_time
    }
    HOLIDAY {
        uuid id PK
        uuid calendar_id FK
        date   date
        string name
    }
    TICKET_SLA {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid policy_id FK
        uuid calendar_id FK
        datetime response_due_at
        datetime resolve_due_at
        bool   response_breached
        bool   resolve_breached
        string state "on_track|at_risk|breached|paused|met"
        datetime paused_at
        int    accumulated_pause_seconds
        datetime last_evaluated_at
    }
```

> `TICKET_SLA` stores the **materialized timer state** per ticket so SLA checks are O(1) reads.
> `BUSINESS_HOURS` + `HOLIDAY` implement timezone/business-calendar-aware targets (FR-SLA-02).

---

## 2.6 Workflows / Escalation

```mermaid
erDiagram
    TENANT ||--o{ ESCALATION_RULE : "owns"
    ESCALATION_RULE ||--o{ ESCALATION_ACTION : "executes"
    ESCALATION_RULE ||--o{ ESCALATION_EVENT : "triggers"
    TICKET ||--o{ ESCALATION_EVENT : "escalated via"

    ESCALATION_RULE {
        uuid id PK
        uuid tenant_id FK
        string name
        jsonb  condition "priority, sla_state, inactivity, category..."
        int    level "escalation tier"
        int    priority "rule ordering"
        bool   is_active
    }
    ESCALATION_ACTION {
        uuid id PK
        uuid rule_id FK
        string action_type "reassign|notify|raise_priority|tag"
        jsonb  config
        int    sort_order
    }
    ESCALATION_EVENT {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid rule_id FK
        string result "success|failed"
        jsonb  detail
        datetime executed_at
    }
```

> Escalation is **rule-driven and data-configured** (FR-ESC-01), evaluated by a Celery worker that
> reads `condition` JSONB and applies `ESCALATION_ACTION` rows in order.

---

## 2.7 Communications

```mermaid
erDiagram
    TENANT ||--o{ CHANNEL : "configures"
    TENANT ||--o{ CONVERSATION : "owns"
    TICKET ||--o{ CONVERSATION : "has"
    CUSTOMER ||--o{ CONVERSATION : "participates"
    CONVERSATION ||--o{ MESSAGE : "contains"
    CHANNEL ||--o{ MESSAGE : "transports"
    MEMBERSHIP ||--o{ MESSAGE : "sent by (agent)"
    CUSTOMER ||--o{ MESSAGE : "sent by (customer)"

    CHANNEL {
        uuid id PK
        uuid tenant_id FK
        string type "email|portal|sms|webhook"
        jsonb  config
        bool   is_active
    }
    CONVERSATION {
        uuid id PK
        uuid tenant_id FK
        uuid ticket_id FK
        uuid customer_id FK
        string subject
        string status "open|closed"
    }
    MESSAGE {
        uuid id PK
        uuid tenant_id FK
        uuid conversation_id FK
        uuid channel_id FK
        string direction "inbound|outbound"
        uuid sender_membership_id FK "nullable"
        uuid sender_customer_id FK "nullable"
        text body
        bool is_internal
        string delivery_status "queued|sent|delivered|failed|bounced"
        string external_id "provider message id"
        datetime created_at
    }
```

> `MESSAGE.external_id` enables **inbound reply matching** (FR-COM-02). Messages are immutable
> (FR-COM-04); corrections are new messages.

---

## 2.8 Notifications

```mermaid
erDiagram
    TENANT ||--o{ NOTIFICATION_TEMPLATE : "owns"
    TENANT ||--o{ NOTIFICATION : "owns"
    MEMBERSHIP ||--o{ NOTIFICATION : "receives"
    MEMBERSHIP ||--o{ NOTIFICATION_PREFERENCE : "configures"

    NOTIFICATION_TEMPLATE {
        uuid id PK
        uuid tenant_id FK
        string event_type
        string channel "email|in_app|sms|webhook"
        string locale
        string subject
        text   body
        bool   is_active
    }
    NOTIFICATION {
        uuid id PK
        uuid tenant_id FK
        uuid recipient_id FK "membership"
        string event_type
        string channel
        jsonb  payload
        string status "queued|sent|failed|read"
        datetime sent_at
        datetime read_at
        string error
    }
    NOTIFICATION_PREFERENCE {
        uuid id PK
        uuid membership_id FK
        string event_type
        string channel
        bool   enabled
        jsonb  quiet_hours
    }
```

---

## 2.9 Reporting / Audit / Infra

```mermaid
erDiagram
    TENANT ||--o{ REPORT_SCHEDULE : "schedules"
    TENANT ||--o{ AUDIT_LOG : "scoped to (nullable = platform)"
    USER   ||--o{ AUDIT_LOG : "actor (nullable = system)"
    TENANT ||--o{ OUTBOX_EVENT : "emits"

    REPORT_SCHEDULE {
        uuid id PK
        uuid tenant_id FK
        string name
        jsonb  definition "metrics, filters, range"
        string cron
        jsonb  recipients
        bool   is_active
    }
    AUDIT_LOG {
        uuid id PK
        uuid tenant_id FK "nullable"
        uuid actor_id FK "nullable = system"
        string action
        string target_type
        uuid   target_id
        jsonb  before
        jsonb  after
        string ip_address
        string user_agent
        datetime created_at
    }
    OUTBOX_EVENT {
        uuid id PK
        uuid tenant_id FK "nullable"
        string event_type
        string aggregate_type
        uuid   aggregate_id
        jsonb  payload
        string status "pending|published|failed"
        datetime created_at
        datetime published_at
    }
```

> `OUTBOX_EVENT` implements the **transactional outbox** — events are committed with the business
> transaction, then dispatched to RabbitMQ, guaranteeing at-least-once delivery (NFR-AVL-05).

---

## 3. Reporting Data (not transactional tables)

Reporting reads are served from **read replicas** and **materialized views** refreshed on a schedule
to keep transactional latency low (FR-RPT-06):

| View | Grain | Purpose |
|---|---|---|
| `mv_ticket_daily` | tenant · day | volume, open/close, backlog |
| `mv_sla_compliance` | tenant · priority · day | response/resolution compliance % |
| `mv_agent_performance` | tenant · agent · day | handled, avg response, avg resolution |
| `mv_category_distribution` | tenant · category · day | category mix |

---

## 4. Indexing Strategy (highlights)

| Table | Index | Rationale |
|---|---|---|
| ticket | `(tenant_id, status, priority, created_at DESC)` | backlog & queue views |
| ticket | `(tenant_id, assignee_id, status)` | "my tickets" |
| ticket | `(tenant_id, customer_id)` | customer history |
| ticket | GIN on `custom_fields`, `subject` FTS | search (FR-INK-09) |
| ticket_sla | `(tenant_id, state, resolve_due_at)` | breach sweep job |
| ticket_activity | `(tenant_id, ticket_id, created_at)` | timeline |
| message | `(tenant_id, conversation_id, created_at)` | thread view |
| notification | `(tenant_id, recipient_id, status)` | in-app inbox |
| audit_log | `(tenant_id, created_at DESC)`, `(target_type, target_id)` | audit queries |
| outbox_event | `(status, created_at)` WHERE status='pending' | dispatcher sweep |

---

## 5. Data Integrity Rules

1. All FKs are `ON DELETE RESTRICT` for business entities (soft-delete instead); `CASCADE` only for
   pure child rows (`*_tag`, `business_hours`).
2. `ticket.number` is unique **per tenant** (`UNIQUE(tenant_id, number)`).
3. `membership` is unique per `(tenant_id, user_id)`.
4. `ticket_sla` is **1:1** with `ticket`.
5. Every tenant-scoped table has RLS policies keyed on `app.current_tenant`.
6. `audit_log`, `ticket_activity`, `outbox_event`, `assignment` are append-only (no UPDATE grants
   to the application role).
