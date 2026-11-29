# Warehouse Management API

Backend for a 5×5 warehouse grid with role-based access, pallet loading and unloading, and
occupancy history.

- UI repository: https://github.com/Kalp-Shah9820/warehouse-management-ui
- Design and API reference: [DESIGN.md](https://github.com/Kalp-Shah9820/warehouse-management-ui/blob/main/DESIGN.md) in the UI repository

## Status

Repository skeleton only. There is no application code yet, so there is nothing to run.

## Requirements

- Python 3.12 (see `.python-version`)

## Get the code

```bash
git clone https://github.com/Kalp-Shah9820/warehouse-management-api.git
cd warehouse-management-api
```

## Planned

- Django 5.2 and Django REST Framework project with a custom user model and `/health/`
- Database models and the `seed_demo` and `reset_demo` commands
- Login, roles and user administration
- Load, unload, map, shuttle and dashboard endpoints
- Configuration through environment variables, listed in [.env.example](.env.example)
- Tests and deployment instructions
