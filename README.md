# Warehouse Management API

Backend for a 5×5 warehouse grid with role-based access, pallet loading and unloading, and
occupancy history.

- UI repository: https://github.com/Kalp-Shah9820/warehouse-management-ui
- Design and API reference: [DESIGN.md](https://github.com/Kalp-Shah9820/warehouse-management-ui/blob/main/DESIGN.md) in the UI repository

## Status

Working now: login, roles and user administration, the warehouse tables, demo data,
configuration from environment variables and the health check. The rest is listed under
[Planned](#planned).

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

In another terminal, check that the API is running:

```bash
curl -i http://127.0.0.1:8000/health/
```

Two messages are expected locally. One says the local-only secret key is in use, the other
(`No directory at: …/staticfiles/`) says static files have not been collected. Neither is a
problem for local use.

## Demo data

`seed_demo` creates one account per role and sample warehouse data. The passwords come from
the environment and have no default, so set your own first:

```bash
export EVAL_ADMIN_PASSWORD="<admin-password>"
export EVAL_AUDITOR_PASSWORD="<auditor-password>"
export EVAL_TECHNICIAN_PASSWORD="<technician-password>"
python manage.py seed_demo
```

It is safe to run again. What it does each time:

- **Accounts:** the three demo accounts get their role, active status and password restored.
  Other accounts are not touched. Changing a demo password signs that account out.
- **Locations and shuttle:** the 25 locations and `SHUTTLE-01`.
- **Pallets:** ten sample pallets, `DEMO-0001` to `DEMO-0010`, only if the pallet table is empty.
- **History:** sample occupancy for any of the past six days that has no value. Days recorded
  from real stock are never overwritten. Today is counted from the pallets in stock.

If a password is missing, the command lists it, changes nothing and exits with status 1.

### Start again from scratch

> **This deletes every user and all warehouse data**, then seeds again.

```bash
SQLITE_PATH=db.sqlite3 python manage.py reset_demo --confirm-reset
```

It refuses to run without `--confirm-reset`, when `DATABASE_URL` is set, or when the database
in use is not the file named by `SQLITE_PATH`.

## Automated evaluation

[evaluation.json](evaluation.json) lists the environment, setup command and health path for a
test harness. It contains no accounts or secrets.

## Endpoints

| Method | Path | Access | Response |
|---|---|---|---|
| GET | `/health/` | Public | 200 `{"status": "ok"}`, or 503 `NOT_READY` if the database does not answer or is not migrated |
| POST | `/api/auth/login/` | Public | 200 with `token` and `user`, or 400 `INVALID_CREDENTIALS` |
| POST | `/api/auth/logout/` | Any role | 204. Deletes the token, which signs the user out everywhere |
| GET | `/api/auth/me/` | Any role | 200 with the current user |
| GET | `/api/users/` | Admin | 200 with all users |
| POST | `/api/users/` | Admin | 201 with the new user. Body: `username`, `password`, `role` |
| PATCH | `/api/users/{id}/` | Admin | 200 with the user. Body: `role`, `is_active`, or both |
| POST | `/api/users/{id}/set-password/` | Admin | 204. Body: `password`. Signs that user out |

Every endpoint except the two public ones needs the header `Authorization: Token <token>`:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/login/   -H "Content-Type: application/json"   -d '{"username": "demo_admin", "password": "<admin-password>"}'

curl http://127.0.0.1:8000/api/users/ -H "Authorization: Token <token>"
```

Without a valid token the answer is 401 `NOT_AUTHENTICATED`. With the wrong role it is 403
`PERMISSION_DENIED`.

User rules:

- `role` can be `AUDITOR` or `TECHNICIAN`. Admins are only created with `seed_demo` or
  `python manage.py createsuperuser`.
- Passwords need at least 12 characters and cannot be common, only digits, or similar to the
  username.
- Usernames are ASCII and unique ignoring case.
- Deactivating a user deletes their token. Users are never deleted.
- Admins cannot deactivate themselves or change their own role (400 `SELF_LOCKOUT`).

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
| `EVAL_ADMIN_USERNAME`, `EVAL_AUDITOR_USERNAME`, `EVAL_TECHNICIAN_USERNAME` | `demo_admin`, `demo_auditor`, `demo_technician` | Demo usernames, used by `seed_demo` |
| `EVAL_ADMIN_PASSWORD`, `EVAL_AUDITOR_PASSWORD`, `EVAL_TECHNICIAN_PASSWORD` | None | Demo passwords. Required by `seed_demo` |

The host and origin variables are comma-separated. Spaces and trailing slashes are removed.

## Tests

```bash
python manage.py test
```

They cover the health check, login, user administration, the role rules for every endpoint, the
settings, the error format, the database constraints, `seed_demo` and `reset_demo`. `WARNING` and `ERROR` lines in the output come from
tests that cause errors on purpose. Run them on SQLite (without `DATABASE_URL`): some check
SQLite's error text.

## Planned

- Load, unload, map, shuttle and dashboard endpoints
- Deployment instructions
