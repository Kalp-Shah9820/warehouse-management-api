# Warehouse Management API

Backend for a 5×5 warehouse grid with role-based access, pallet loading and unloading, and
occupancy history.

- Hosted API: https://warehouse-management-api-1liu.onrender.com ([health check](https://warehouse-management-api-1liu.onrender.com/health/)).
  It has no page at `/`, so a 404 there is normal.
- Hosted app: https://warehouse-management-ui-htqk.onrender.com
- UI repository, with the main README: https://github.com/Kalp-Shah9820/warehouse-management-ui
- Design and API reference: [DESIGN.md](https://github.com/Kalp-Shah9820/warehouse-management-ui/blob/main/DESIGN.md) in the UI repository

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
| GET | `/api/locations/` | Any role | 200 with all 25 locations, each with its `pallet` or `null` |
| GET | `/api/locations/{code}/` | Any role | 200 with one location |
| GET | `/api/pallets/?status=&search=` | Any role | 200 with up to 200 pallets, newest first |
| POST | `/api/operations/load/` | Technician, admin | 201 with the pallet |
| POST | `/api/operations/unload/` | Technician, admin | 200 with the pallet. Body: `location_code`, and optionally `pallet_number` |
| GET | `/api/shuttle/` | Any role | 200 with identifier, status and battery |
| GET | `/api/dashboard/summary/` | Auditor, admin | 200 with counts, 7-day history and the last 10 movements |
| GET | `/api/movements/?limit=` | Auditor, admin | 200 with the newest movements. `limit` is 1–200, default 50 |

Every endpoint except the two public ones needs the header `Authorization: Token <token>`:

```bash
curl -X POST http://127.0.0.1:8000/api/auth/login/ \
  -H "Content-Type: application/json" \
  -d '{"username": "demo_admin", "password": "<admin-password>"}'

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

### Load and unload

```bash
curl -X POST http://127.0.0.1:8000/api/operations/load/ \
  -H "Authorization: Token <token>" -H "Content-Type: application/json" \
  -d '{"pallet_number": "P-1002", "barcode": "8901234567890", "product_name": "Bearings", "quantity": 40, "location_code": "B2"}'

curl -X POST http://127.0.0.1:8000/api/operations/unload/ \
  -H "Authorization: Token <token>" -H "Content-Type: application/json" \
  -d '{"location_code": "B2", "pallet_number": "P-1002"}'
```

`pallet_number` is optional when unloading. If it is sent and another pallet is there by now,
nothing is unloaded.

| Field | Rule |
|---|---|
| `pallet_number` | 3–32 letters, digits or hyphens. Not already in stock |
| `barcode` | 4–64 letters or digits. Not already in stock |
| `product_name` | 1–120 characters |
| `quantity` | Whole number, 1–100000 |
| `location_code` | `A1` to `E5`, but not the transfer point `A1` |

Text is trimmed. Pallet number, barcode and location code are converted to upper case.

| Status | Code | When |
|---|---|---|
| 400 | `VALIDATION_ERROR` | A field breaks a rule, or the location does not exist |
| 400 | `TRANSFER_POINT` | The location is A1 |
| 409 | `LOCATION_OCCUPIED` | The location already holds a pallet |
| 409 | `DUPLICATE_PALLET` | The pallet number is already in stock |
| 409 | `DUPLICATE_BARCODE` | The barcode is already in stock |
| 409 | `LOCATION_EMPTY` | There is no pallet to unload |
| 409 | `PALLET_MISMATCH` | The location holds a different pallet than the `pallet_number` sent |

### Dashboard history

`history` has seven days in UTC, oldest first, ending with today. `source` says where each
value comes from:

- `RECORDED`: counted from real stock. Today is always counted live.
- `SAMPLE`: created by `seed_demo`.
- `CARRIED`: no snapshot that day, so it repeats the day before.

### Errors

Errors use one format. `fields` names the inputs that caused the error, if any:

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

## Differences between local and hosted operation

| | Local | Hosted |
|---|---|---|
| Database | SQLite file | Postgres (`DATABASE_URL`) |
| Server | `runserver` | gunicorn, 1 process with 4 threads |
| Simultaneous changes | One transaction at a time: it takes SQLite's write lock when it starts | Row locks on the location and the shuttle |
| Secret key | Falls back to a public, local-only key | Required, the app does not start without it |
| HTTPS | No | Required by the host, with HSTS |
| Allowed UI origins | The local app by default | Only those in `CORS_ALLOWED_ORIGINS` |

The database rules (one pallet per location, no duplicates) are the same on both.

## Tests

```bash
python manage.py test
```

They cover the health check, login, user administration, the role rules for every endpoint, the
settings, the error format, the database constraints, `seed_demo`, `reset_demo`, loading and
unloading, simultaneous operations and the dashboard. `WARNING` and `ERROR` lines in the output
come from tests that cause errors on purpose. The six concurrency tests need real row locks and are
skipped on SQLite. Of the 188 tests, 182 run on SQLite and all 188 on Postgres.

To run everything on Postgres, set `DATABASE_URL` to a server where the user may create
databases. The tests create and delete their own database, named `test_<database>`:

```bash
DATABASE_URL="postgresql://<user>:<password>@localhost/<database>" DJANGO_SECRET_KEY="<any-value>" \
  python manage.py test --noinput
```

## Deployment

The API runs as a Render web service with a Neon Postgres database. Both have a free plan. Put
them in the same region (for example Render *Singapore* and Neon *AWS Singapore*), because
every request makes several database queries.

### 1. Database (Neon)

1. Create a project with Postgres 18, or the newest version offered, in the chosen region.
2. Open **Connect**, turn **Connection pooling** off and copy the connection string. It looks
   like `postgresql://<user>:<password>@<host>/<database>?sslmode=require&channel_binding=require`,
   and the host must not contain `-pooler`.

Neon recommends the direct connection for migrations. The app uses the same one, since it opens
only 4 connections.

### 2. Web service (Render)

Create a **Web Service** from this repository with these settings:

| Setting | Value |
|---|---|
| Language | Python 3 |
| Branch | `main` |
| Root Directory | (empty) |
| Build Command | `pip install -r requirements.txt && python manage.py collectstatic --noinput && python manage.py migrate --noinput` |
| Start Command | `python -m gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --threads 4 --timeout 60` |
| Health Check Path | `/health/` |

Environment variables:

| Variable | Value |
|---|---|
| `DATABASE_URL` | The Neon connection string |
| `DJANGO_SECRET_KEY` | A long random value (Render's **Generate** button) |
| `DJANGO_DEBUG` | `false` |
| `DJANGO_ALLOWED_HOSTS` | The service's host name, such as `<service>.onrender.com` |
| `CORS_ALLOWED_ORIGINS` | The UI's address, such as `https://<ui-host>`. Leave it out until the UI is hosted |

Do not set `PORT` or `WEB_CONCURRENCY` (Render sets them), `PYTHON_VERSION` (`.python-version`
selects 3.12) or any `EVAL_*` variable (they are only needed for seeding).

If Render gives the service a different host name than expected, update `DJANGO_ALLOWED_HOSTS`.
Until then the health check gets a 400 and the deployment fails.

Migrations run during the build, before the new version receives traffic. Free services have no
shell and no one-off jobs, so there is nowhere else to run them.

### 3. Demo data

Seed once, from your own computer. Create a file outside the repository, such as
`../hosted.env`. Keep the quotes: the `&` in the URL would otherwise break the command.

```bash
DATABASE_URL='<neon-connection-string>'
DJANGO_SECRET_KEY='<any-value>'
EVAL_ADMIN_PASSWORD='<admin-password>'
EVAL_AUDITOR_PASSWORD='<auditor-password>'
EVAL_TECHNICIAN_PASSWORD='<technician-password>'
```

```bash
( set -a; source ../hosted.env; set +a; python manage.py seed_demo )
```

The parentheses matter. They keep `DATABASE_URL` out of your shell, so a later `runserver` or
`test` does not use the hosted database.

Do not add `seed_demo` to the build or start command. Each run adds sample values for recent
days without a snapshot, which would hide the real history.

### 4. Check

```bash
curl -i https://<service>.onrender.com/health/
```

Expect `200` and a `Strict-Transport-Security` header.

### What to expect

- A free Render service sleeps after 15 minutes without traffic. The next request takes about a
  minute.
- A free Neon database sleeps after 5 minutes. It wakes within a second, and the app reconnects
  by itself because connections are checked before use.
- The health check reads the database, so Render restarts the service if the database stays
  unreachable.
