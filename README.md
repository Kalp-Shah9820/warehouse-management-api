# Warehouse Management API

Backend for a 5×5 warehouse grid with role-based access, pallet loading and unloading, and
occupancy history.

- UI repository: https://github.com/Kalp-Shah9820/warehouse-management-ui
- Design and API reference: [DESIGN.md](https://github.com/Kalp-Shah9820/warehouse-management-ui/blob/main/DESIGN.md) in the UI repository

## Status

Working now: the Django project, the custom user model, configuration from environment
variables and the health check. The rest is listed under [Planned](#planned).

## Requirements

- Python 3.12 (see `.python-version`)

No database server is needed. SQLite is used unless `DATABASE_URL` is set.

## Run locally

```bash
git clone https://github.com/Kalp-Shah9820/warehouse-management-api.git
cd warehouse-management-api

python -m venv .venv               # use python3.12 on Linux or macOS
. .venv/bin/activate               # Windows Git Bash: . .venv/Scripts/activate
pip install -r requirements.txt

python manage.py migrate --noinput
python manage.py runserver 127.0.0.1:8000 --noreload
```

In another terminal, check that it is running:

```bash
curl -i http://127.0.0.1:8000/health/
```

Two messages are expected locally. One says the local-only secret key is in use, the other
(`No directory at: …/staticfiles/`) says static files have not been collected. Neither is a
problem for local use.

## Endpoints

| Method | Path | Access | Response |
|---|---|---|---|
| GET | `/health/` | Public | 200 `{"status": "ok"}`, or 503 `NOT_READY` if the database does not answer or is not migrated |

Errors use one format:

```json
{"error": {"code": "NOT_FOUND", "message": "Not found.", "fields": {}}}
```

## Environment variables

[.env.example](.env.example) is a template. Django does not read `.env` by itself, so load it
into the shell first: `set -a; source .env; set +a`. An empty variable counts as not set.

| Variable | Default | Purpose |
|---|---|---|
| `DJANGO_SECRET_KEY` | Local-only key | Required when `DATABASE_URL` is set |
| `DJANGO_DEBUG` | `false` | Detailed error pages. Keep off when hosted |
| `DJANGO_ALLOWED_HOSTS` | `127.0.0.1,localhost` | Host names the API answers to |
| `CORS_ALLOWED_ORIGINS` | `http://127.0.0.1:5173,http://localhost:5173`, or none when `DATABASE_URL` is set | UI origins allowed to call the API |
| `CSRF_TRUSTED_ORIGINS` | None | Trusted origins for Django's CSRF check |
| `SQLITE_PATH` | `db.sqlite3` in this folder | SQLite file |
| `DATABASE_URL` | None | Postgres URL. Replaces SQLite. SSL is required unless the host is local |

The host and origin variables are comma-separated. Spaces and trailing slashes are removed.

## Tests

```bash
python manage.py test
```

They cover the health check, the user model, the settings and the error format. `WARNING` and
`ERROR` lines in the output come from tests that cause errors on purpose.

## Planned

- Warehouse models and the `seed_demo` and `reset_demo` commands
- Login, roles and user administration
- Load, unload, map, shuttle and dashboard endpoints
- Deployment instructions
