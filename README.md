# Enterprise Inquiry Management System

Multi-tenant inquiry, ticketing, SLA and reporting platform built as a **modular monolith**
(Django + Django REST Framework) with a React/TypeScript SPA, PostgreSQL, Redis, Celery and
RabbitMQ, containerized with Docker.

> **Progress:** Phase 1 (Architecture) ✅ · Phase 2 (Django Backend Foundation) ✅
> See [DEVELOPMENT_PROGRESS.md](DEVELOPMENT_PROGRESS.md) for the full roadmap.

---

## Live Demo

The app is deployed publicly at **https://paraf12.pythonanywhere.com**

Demo logins (password for all accounts: `Str0ng!Passw0rd`):

| Email | Role | Portal |
|---|---|---|
| `acme.customer@example.com` | Customer | `/portal/` |
| `acme.agent@example.com` | Support Agent | `/workspace/` |
| `acme.manager@example.com` | Manager | `/admin/` |
| `root@example.com` | System Admin | `/admin/` |

API docs: https://paraf12.pythonanywhere.com/api/docs/

---

## Technology Stack

| Layer | Technology |
|---|---|
| Language | Python 3.8+ |
| Backend | Django 4.2 LTS · Django REST Framework |
| API docs | drf-spectacular (OpenAPI 3 / Swagger / ReDoc) |
| Database | PostgreSQL (SQLite fallback for local dev) |
| Cache / Queue | Redis · Celery · RabbitMQ |
| Frontend | React · TypeScript |
| Delivery | Docker |

---

## Project Structure

```
.
├── config/                 # Project configuration
│   ├── settings/           # base.py / development.py / production.py
│   ├── api/v1/urls.py      # Versioned API routing
│   ├── urls.py             # Root URLconf (admin, health, schema, API)
│   ├── celery.py           # Celery application
│   ├── wsgi.py / asgi.py
├── apps/                   # Bounded-context Django apps (modular monolith)
│   ├── accounts/           # Custom user model, auth, profiles  (implemented)
│   ├── tenants/ rbac/ customers/ inquiries/ routing/ sla/
│   ├── workflows/ communications/ notifications/ reporting/
│   └── audit/ integrations/                                    (skeletons)
├── common/                 # Cross-cutting utilities (base models, errors, pagination, health)
├── frontend/               # React 19 + TS + Vite SPA (Customer Portal, Agent Workspace, Admin)
├── docs/                   # Phase 1 architecture & design documents
├── requirements/           # base.txt / development.txt / production.txt
├── tests/                  # Test suite
├── manage.py
├── .env.example
└── DEVELOPMENT_PROGRESS.md
```

---

## Getting Started

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
pip install -r requirements/development.txt
```

### 3. Configure environment variables

```powershell
Copy-Item .env.example .env
```

Then edit `.env`. Key values:

| Variable | Description |
|---|---|
| `SECRET_KEY` | Django secret key (generate a long random string) |
| `DEBUG` | `True` for local development |
| `DB_ENGINE` | `postgresql` (default) or `sqlite3` (local fallback) |
| `DB_NAME`/`DB_USER`/`DB_PASSWORD`/`DB_HOST`/`DB_PORT` | PostgreSQL connection |
| `REDIS_URL` | Redis cache URL (production) |
| `CELERY_BROKER_URL` | RabbitMQ broker URL |
| `CORS_ALLOWED_ORIGINS` | Comma-separated SPA origins |

> **Database note:** PostgreSQL is the system of record. This project supports a `sqlite3`
> engine for local development/CI where no PostgreSQL server is available — set
> `DB_ENGINE=sqlite3` in `.env` for that case. Use `DB_ENGINE=postgresql` with the DB_* values
> for the intended configuration.

### 4. Apply migrations

```powershell
python manage.py migrate
```

### 5. Create a superuser (optional)

```powershell
python manage.py createsuperuser
```

### 6. Run the development server

```powershell
python manage.py runserver
```

### 7. Run the frontend (optional)

```powershell
cd frontend
npm install
npm run dev
```

The Vite dev server runs on `http://localhost:5173` and proxies `/api` to
`http://localhost:8000`. Three role-based experiences are served:

| Area | Route prefix | Who |
|---|---|---|
| Customer Portal | `/portal/` | `customer` role |
| Agent Workspace | `/workspace/` | `support_agent`, `team_leader`, `manager`, `system_admin` |
| Management Dashboard | `/admin/` | `manager`, `system_admin` |

---

## Key Endpoints

| URL | Purpose |
|---|---|
| `/health/live` | Liveness probe (no dependencies) |
| `/health/ready` | Readiness probe (database + cache) |
| `/admin/` | Django admin |
| `/api/schema/` | OpenAPI 3 schema (JSON) |
| `/api/docs/` | Swagger UI |
| `/api/redoc/` | ReDoc |
| `/api/v1/auth/me/` | Current authenticated user (v1 API) |

---

## Running Tests

```powershell
python manage.py test tests
```

---

## Code Quality

```powershell
black .        # formatting
ruff check .   # linting
```

---

## Architecture Notes

- **Modular monolith:** one Django project, one app per bounded context. Apps communicate only
  through service interfaces and internal events — never by importing each other's models.
- **Settings split:** `base.py` holds shared config; `development.py` and `production.py` override
  per environment. Selected via `DJANGO_SETTINGS_MODULE`.
- **Deny-by-default API:** DRF defaults to `IsAuthenticated`; error responses use an RFC 7807
  problem-details envelope (`common.exceptions`).
- **API versioning:** URL-path versioning (`/api/v1/`) with `URLPathVersioning`.

Full design documentation lives in [`docs/`](docs/).
