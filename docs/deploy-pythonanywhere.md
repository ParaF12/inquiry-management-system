# Deploying to PythonAnywhere (free, no credit card)

PythonAnywhere's free tier hosts the whole app — Django serves both the API
and the built React SPA from a single domain, so no CORS or second host is
needed. SQLite is used as the database (data persists on PythonAnywhere).

Live URL will be: `https://<your-username>.pythonanywhere.com`

## 1. Create the account

1. Go to https://www.pythonanywhere.com and sign up (GitHub login works).
2. Pick a username — your site URL is `<username>.pythonanywhere.com`.

## 2. Create the web app

1. Dashboard → **New Web App** → **Manual configuration**.
2. Choose **Python 3.10** (Django 4.2 compatible; 3.8–3.12 all work).
3. Wait for the default Flask app to be created, then continue below.

## 3. Clone the repo (Bash console)

Open the **Bash** console on PythonAnywhere and run:

```bash
git clone https://github.com/ParaF12/inquiry-management-system.git ~/ims
cd ~/ims
```

The repo is public, so no GitHub credentials are needed.

## 4. Virtualenv + dependencies

Still in the Bash console:

```bash
mkvirtualenv --python=python3.10 ims-venv
workon ims-venv
pip install -r requirements/production.txt
```

## 5. Configure the web app (Web tab)

In the **Web** tab:

- **Virtualenv:** `/home/<username>/.virtualenvs/ims-venv`
- **WSGI configuration file:** replace the contents with:

```python
import os
import sys

path = "/home/<username>/ims"
if path not in sys.path:
    sys.path.insert(0, path)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

Replace `<username>` with your PythonAnywhere username (two places).

## 6. Environment variables (Web tab → Environment variables)

Add these:

| Variable | Value |
|---|---|
| `DJANGO_SETTINGS_MODULE` | `config.settings.production` |
| `SECRET_KEY` | a long random string (generate one, e.g. `python -c "import secrets;print(secrets.token_urlsafe(50))"`) |
| `ALLOWED_HOSTS` | `<username>.pythonanywhere.com` |
| `DB_ENGINE` | `sqlite3` |
| `DEBUG` | `False` |

## 7. Migrate + seed (Bash console)

```bash
cd ~/ims
workon ims-venv
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py seed_tenants
python manage.py createsuperuser
```

## 8. Reload

Back on the **Web** tab click the green **Reload** button. Your app is live at
`https://<username>.pythonanywhere.com` — the React SPA is served at `/` and
the API at `/api/v1/` (Swagger docs at `/api/docs/`).

## Demo logins (after `seed_tenants`)

Password for all seeded users: `Str0ng!Passw0rd`

| Email | Portal |
|---|---|
| `acme.customer@example.com` | Customer portal |
| `acme.agent@example.com` | Agent workspace |
| `acme.manager@example.com` | Management dashboard |
| `root@example.com` | System admin |

## Limitations of the free tier

- CPU/daily-request quotas apply; the site may be slow under load.
- Outbound internet is restricted to a whitelist — Celery workers, RabbitMQ,
  Redis and SMTP email do **not** run. The notification outbox still records
  events; emails fall back to console logging.
- SQLite file lives on PythonAnywhere's persistent storage — it survives
  reloads but is not backed up automatically.
