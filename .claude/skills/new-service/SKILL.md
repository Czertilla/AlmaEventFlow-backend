---
name: new-service
description: Add a new backend microservice to AlmaEventFlow - package layout, migrations, compose block, Traefik guard and outage rule, monolith wiring, contract tests. Use when creating a service under src/ or wiring an existing one into compose or the monolith.
---

# New service

1. **Package.** Copy the shape of `src/org` (simple CRUD) or `src/event`: `api/v1/{router,schema}`,
   `dto/`, `models/` (re-exports every ORM class), `repository/`, `uow/`, `service/`, `dependency/`,
   `exc/`, `filter/`. `main.py` is exactly
   `from <service>.app.app import app  # noqa: F401  # pyright: ignore[reportUnusedImport]`.
2. **Health.** `api/v1/router/health.py` = `health_router("<service>")`.
3. **Migrations.** A `[<service>]` section in `alembic.ini` (`script_location`,
   `version_locations = migrations/versions/<service>`, `database_name`), the folder
   `migrations/versions/<service>/`, then `uv run alembic -n <service> upgrade head`.
4. **Compose.** A block with `<<: *microservice` in the `microservices` profile (`notify`'s is the
   template), `IN_MEMORY_BROKER=false`, its own `DB_NAME`, the healthcheck through
   `core/utils/healthcheck.py`.
5. **Traefik** (`docker/AGENTS.md`): `loadbalancer.healthcheck.*` labels, a `<service>-guarded` entry in
   `docker/traefik/dynamic/failover.yml`, the router pointing at `<service>-guarded@file`, and the prefix
   in the `outage` rule.
6. **Monolith.** `include_routers(app)` in `aef/api/__init__.py`; a lifespan with background work goes
   into `aef/app/contextmanager.py`.
7. **Keys.** A service that verifies access tokens needs `RSA_PUBLIC_KEY_PATH` mounted. A service that
   signs something others verify gets its own RSA pair.
8. **Tests.** Register the version in `tests/contract/_registry.py`, add its snapshot and golden files
   (`UPDATE_CONTRACTS=1` only for this new version), add the layers to `MIGRATED_LAYERS`,
   `tests/<service>/test_<service>_api.py` and `test_<service>_filters.py`.
9. Write `src/<service>/AGENTS.md` (+ `CLAUDE.md` with `@AGENTS.md`) for what is particular to it.
