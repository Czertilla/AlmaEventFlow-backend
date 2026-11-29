# AGENTS.md

Instructions for AI coding agents (and human contributors skimming for conventions) working in
this repository: the conventions every service shares, observed in its code, migrations and git
history. Follow it over generic assumptions. What is particular to one service lives next to it
(see "Where things are documented" at the end); read that file before changing the service.

## Project shape

AlmaEventFlow (AEF) is a **multi-service backend** for a student-collective event-management
platform, managed with `uv` as a single workspace (`pyproject.toml` at repo root, one `uv.lock`).
There is no single "the backend" entrypoint — `src/` holds one directory per deployable service,
sharing one codebase and one dependency-resolution graph:

- `src/core/` — shared library every service imports (`from core.xxx import ...`). Config
  (`core/config/settings.py`, one `Settings` class read by every service — safe to add a
  service-specific field here even if only one service uses it), the SQLAlchemy/Beanie UoW and
  repository abstractions, the Kafka broker wrapper (`core/broker/kafka.py`), JWT verification
  (`core/utils/jwt/`), and the EDA message envelopes (`core/schema/message/`).
- `src/user/`, `src/profile/`, `src/org/`, `src/event/`, `src/geo/`, `src/mail/`, `src/notify/`,
  `src/bot/` — independent microservices. Each has its own Postgres database (`DB_NAME` env var),
  its own `Dockerfile`, `run.sh`, `main.py` (`from <service>.app.app import app  # noqa: F401  #
  pyright: ignore[reportUnusedImport]` — the import is the ASGI entrypoint `uvicorn
  <service>.main:app` points at, not dead code; both suppressions are required, one per linter, or
  `ruff --fix`/`basedpyright` strict mode will each independently "clean up" what looks like an
  unused import and silently break the entrypoint), and its own `api/`, `models/`, `service/`,
  `uow/`, `repository/`, `schema/`, `dependency/` subtree.
- `src/aef/` — the **monolith entrypoint**. `aef.app.app` builds one `FastAPI` app that mounts
  every service's HTTP routers (`aef/api/__init__.py`, each service's `include_routers(app)`) and
  aggregates lifespans that own background work (`AEFContextManager` wraps e.g.
  `NotifyContextManager` — without this, workers like the notify outbox publisher never start in
  the combined process). Toggled by `MONOLITH=true`. Not every service is necessarily wired into
  the monolith yet — check `aef/api/__init__.py` and `aef/app/contextmanager.py` before assuming
  a given service runs there.
- `docker-compose.yml` runs **one deployment mode at a time**, a compose profile: `monolith` (`aef`
  at the bare API host) or `microservices` (`user`, `mail`, `profile`, `event`, `org`, `geo` and
  `notify`, Traefik `PathPrefix('/<service>')`). The choice is global:
  `COMPOSE_PROFILES=monolith|microservices` in `.env`, or `scripts/deploy.sh --mode <mode>`.
  Infrastructure (`pg`, `kafka`, `redis`, `frontend`, `traefik`, `status-page`) always runs; a bare
  `docker compose up` therefore starts no application. Two things never start by themselves, each
  in its own opt-in profile: the Telegram `bot` (it is not in the monolith and usually runs on
  another host than Kafka, so a second copy would fight over the same updates) and `kafka-ui`
  (profile `tools`: it publishes port 8088 without a password). Name them (`up bot`), put them in
  `COMPOSE_PROFILES` (`monolith,bot`) or pass `scripts/deploy.sh --with bot|tools`. Separate
  processes cannot share an in-memory broker, so every microservice block forces
  `IN_MEMORY_BROKER=false` (Kafka coordinates still come from `.env`). The aggregated OpenAPI
  (`/openapi.json`) exists only in the monolith. New services get their own container block
  mirroring an existing one (`notify`'s is a good template, with `<<: *microservice`) and are wired
  into the monolith too.
- Every HTTP service serves `GET /<service>/v1/health` (`router/health.py` =
  `health_router("<service>")` from `core/api/v1/health.py`, a liveness probe with no DB access)
  and its compose block probes it through `core/utils/healthcheck.py` (the slim image has no
  curl). The `aef` container probes `/user/v1/health` only: the monolith mounts every service's
  router. `tests/contract/test_compose_healthchecks.py` checks each probe path against the service's
  contract snapshot.
- **Outage and maintenance pages are Traefik's job**, and `scripts/deploy.sh` switches the
  maintenance mode around a deploy: `docker/AGENTS.md`. A new routed service needs the healthcheck
  labels, a `<service>-guarded` entry and its prefix in the `outage` rule.
- The frontend probes the same health endpoint and never marks a service down from one failed
  request: `frontend/AGENTS.md`.
- **Signing keys are a start-up requirement, there is no fallback.** The access tokens are RS256;
  `create_jwt_auth` reads `RSA_PUBLIC_KEY_PATH` through `core.utils.keys.read_key`, which logs CRITICAL
  and raises `KeyMissingError` while the service imports its dependencies, so a service that verifies
  tokens does not start without the public key (the microservice images carry none: mount it). `user`
  makes its own pair only in the monolith (`ensure_access_keys`, also run first by `aef/__init__.py`,
  before any router builds a verifier); outside the monolith missing keys stop it. A shared secret
  never stands in for a key: `USER_SECRET` is gone, `PASS_SECRET` signs only the verification and reset
  tokens that `user` itself reads.
- `frontend/` is a **git submodule** (Ionic Vue) — treat it as a separate deployable; its API
  client (`frontend/src/api/generated/`) is Orval-generated from `frontend/api_schema/openapi.json`.
- `migrations/` is shared: one Alembic environment, but `alembic.ini` has a `[<service>]` section
  per service (`script_location`, `version_locations = migrations/versions/<service>`,
  `database_name`), and `migrations/env.py` picks the target service from `-n <service>` and does
  `__import__(f"{service}.models", fromlist=["*"])` — every service needs a `<service>/models/`
  package (not `model/`, singular, which is just where the ORM classes live) that re-exports every
  ORM class, or autogenerate/upgrade silently sees no tables. Run migrations with
  `alembic -n <service> upgrade head`; new revisions go under `migrations/versions/<service>/`.

## Event-driven sync between services (EDA)

- Kafka via `faststream` (`core/broker/kafka.py`); `IN_MEMORY_BROKER=true` swaps in an in-process
  broker for tests/local dev without a real Kafka.
- **Every EDA message's `data` field is a `list[T]`**, even for a single entity — created/updated/
  deleted events always carry a batch (`core/schema/message/core.py`'s `MQEvent`). Publishers wrap
  single entities in a one-element list; consumers iterate the list inside one UoW transaction.
  `core/database/sqlalchemy/mixins/repositories.py` has `upsert_many` if a per-item loop needs
  batching later.
- Cross-service identity is **`person_id`**, not any one service's own primary key. It's embedded
  directly in the user-facing JWT (`sub`/`per` claims, `core/utils/jwt/auth.py`) and is what
  authorization checks compare against locally-owned rows (e.g. `event`'s
  `verify_collective_principal`/`verify_member_person`, `event/dependency/principal.py`).
  Projections of upstream data (e.g. `notify`'s local `account` table, sourced from `user`'s
  `account.*` Kafka events) generally key on the owning service's id but also carry `person_id`
  for exactly this cross-service join.
- A read-model projection sourced from another service's events (e.g. `notify.account`,
  `user.person`) never has a DB-level FK to the source table — it's a different database. `user_id`/
  `person_id` columns on these projections are "raw" UUIDs by design; the row can legitimately
  arrive before, or never, or the local row can pre-date the projection (eventual consistency).

## Service-layer convention: `_`-helpers vs. public methods

Across `src/*/service/*.py`:

- **`_`-prefixed methods** (`_create`, `_read`, `_update`, `_upsert`, `_delete`, domain resolvers)
  are CRUD helpers decorated `@required_transaction` (`core/service/base.py`). They do **not** open
  or commit a transaction — they operate on `self.uow.<repo>`/`self.uow.session` so a parent
  service can compose them inside its own transaction (e.g. `event/service/event.py`'s
  `create_with_collective` calls `attendance_service._create(...)`).
- **Public methods** (`create`, `read`, `patch`, `put`, `delete`, `search`, composite ones) are the
  external interface: they open `async with self.uow`, delegate to `_`-helpers, `commit`, and
  publish EDA events **after** commit. They must not call `self.uow.<repo>.<crud>` directly.
- Every service extends `BaseService[ABCUnitOfWork]` (or a narrower bound) for `self.uow`; a
  mutating method not decorated `@required_transaction` and called outside `async with uow` raises
  `RequiredTransactionException` — this is a deliberate fail-loud mechanism, not a lint nit.
- A UoW class declares its repositories as type hints; `BaseUOW.__aenter__` instantiates them, so
  `self.uow.<name>` exists only inside `async with uow`. A service never constructs a repository
  (`PartnerRepository(uow.session)`-style code is wrong) and never runs `select()`/`update()`
  through `self.uow.session`: a query is a repository method (`add_entity` stores an ORM
  instance). A service that needs another repository uses a composed UoW (`EventComposeUOW`).

## API layer, DTOs and schema versioning

Every HTTP service follows this: `event`, `org`, `geo`, `profile`, `notify`, `bot` and `user`
(`mail` serves only its health endpoint over HTTP). A new service copies the shape of `org` (simple CRUD) or `event`.

- A service's HTTP API lives in `<service>/api/v<N>/router/` + `<service>/api/v<N>/schema/`
  (horizontal split, same as everywhere else — not per-entity packages, so schemas can import
  each other freely). `api/v<N>/__init__.py` aggregates the routers with
  `load_common(f"{__name__}.router", ...)`. A released `v<N>` schema never changes shape: a
  breaking change is a new `v<N+1>` package (v2 may import v1 schemas, never the reverse).
- Shared schema building blocks are versioned the same way: `core/schema/v1/` holds `PageV1`,
  `PageParamV1`, `PaginationV1`, and the schema mixins in `core/schema/v1/mixin/`
  (`FromDTOMixinV1`, `ToDTOMixinV1` in `dto.py`; `PatchModelV1`, `UUIDMixinV1`, `TimestampMixinV1`,
  … in `model.py`). Class names carry the `V1` suffix; a breaking change is a `…V2` class in
  `core/schema/v2/`, never an edit to the V1 one.
- Services and repositories are **DTO-only**: `<service>/dto/*.py` are frozen/slots dataclasses
  (`core/dto/`: `FieldsSetDTOMixin`, `dto_dict`, `dto_from_orm`, `PageDTO`/`PageParamDTO`/
  `PaginationDTO`); they never import `<service>.api.*` or `core.schema.*`. The router converts at
  the edge: request `schema.to_dto()` (set `__dto_cls__`), response `Read.from_dto(dto)`, list
  `PageV1[Read].from_dto(page_dto)`, page query `page_param.to_dto()`.
- `Filter` classes (fastapi-filter) stay ORM-bound in `<service>/filter/`; the service takes a
  `…FilterDTO` and rebuilds the `Filter` with `Filter.from_dto` right before the repository call.
- Filters reach across relations on purpose: `IdentityFilterMixin` (`id`, `id__in`) on every
  resource an admin page links to, `RelatedSearchFilter.Constants.search_paths` lets `search` match
  columns of related rows (a chain walked through `has()`: an attendance is found by the person's
  name, the collective or the event), and an attendance is narrowed by `collective_id`, `event_id`
  and `person_id` through its participation and member. `MemberFilter` hides inactive members unless
  `include_inactive=true`; `is_active` alone cannot say "any". A filter DTO that has `id` extends
  `IdentityFilterDTOMixin`, which already carries the timestamp fields (two slotted dataclass bases
  cannot be combined). A field a filter resolves itself is set to `None` around `super().filter()`
  and restored after: `fastapi_filter` would look for it as a column.
- List endpoints sort and filter through `core/filter/`: `OrderedFilter` accepts only the fields in
  `Constants.order_fields` (anything else is a 422, and the allowed fields are listed in the
  `order_by` description), `TimestampFilterMixin` adds `created_at__gte/lte`, `edited_at__gte/lte`
  and `edited_at__isnull`, `RelatedSearchFilter` extends `search` over one related row with an
  `EXISTS`. `search` also finds a row by its id (`OrderedFilter._search_clauses`,
  `core.filter.identity.id_search_clause`): a whole uuid, the start of one (6+ hex characters) or a
  whole number for an integer key, so no list of an admin page needs a second box for it. A sort key that is not a model column (event `status`/`level`/`type`, ordered by the
  lookup id) is mapped in the filter's own `sort()`. Every filter field must exist on its
  `…FilterDTO`. Routers import `FilterDepends` from `core.filter.depends`, not from
  `fastapi_filter`: the original drops field descriptions from the OpenAPI schema.
- Detail reads carry `created_at`/`edited_at` (`TimestampMixinV1`) wherever the ORM row has
  `TimestampMixin`. The mixin sets `eager_defaults`, so a flushed row already has its computed
  `edited_at`; the columns have no server default, so a raw SQL insert must pass `created_at`. Each
  service's `ModuleBase` carries the `BasePreference` type map, which makes `datetime` a
  `timestamptz` — without it a tz-aware filter value fails in asyncpg.
- `PatchModelV1.model_dump()` already drops unset fields; never pass `exclude_unset` to it (it
  raises). PATCH handlers build `…Patch(id=..., **body.model_dump())` and `to_dto()` it.
- SQLAlchemy async cannot lazy-load: a service converting an ORM row to a DTO must hold every
  relationship it reads (eager options on the repository, or re-read the row with `_read` after
  `add_n_return`/`update_one`/`upsert`). Convert to the DTO before `commit()` — the monolith
  session maker expires attributes on commit.
- `user` is the exception to "services know nothing about the API library": `UserService` is
  DTO-only and library-free, and `user/api/manager.py` (`UserManager`, a fastapi-users
  `BaseUserManager`) is the adapter. It turns fastapi-users schemas into DTOs, calls the service
  and maps the domain exceptions in `user/exceptions/account.py` back to fastapi-users' ones. Cookies
  and `Request`/`Response` handling live in `user/utils/auth_response.py` and the routers, never in
  the service.

### Contract tests (`tests/contract/`)

They pin the API of every released version and the isolation between the service layer and the
schemas. No DB or Docker needed; `uv run pytest tests/contract` takes ~2min (each service's OpenAPI
is generated in its own subprocess with a pinned env, so a local `.env` cannot change a snapshot).

- `snapshots/<service>/<vN>.json` — the OpenAPI paths and reachable components of each service
  version. `test_every_api_version_has_a_snapshot` fails for a new version without a snapshot or a
  snapshot whose version is gone.
- `golden/<package>.json` — schema characterization: a deterministic sample payload per schema
  class (`required` and `full` variants) → validated → dumped → mapped to its DTO (`mapped`/
  `dropped` fields). Catches what OpenAPI cannot show: custom validators, aliases, defaults,
  `fields_set` semantics, a schema field silently not reaching the DTO.
- `golden/<package>_from_dto.json` — a sample service DTO rendered through its response schema
  (`RESPONSES` in `test_service_schema_isolation.py`). A new schema with `from_dto` must be
  registered there or the pairing test fails.
- `test_service_layer_does_not_depend_on_api_schemas` — AST scan: the layers listed in
  `MIGRATED_LAYERS` never import `<service>.api` or `core.schema.v<N>`. Add a service there when
  it is migrated.
- Router behaviour is not covered by the OpenAPI snapshot, so each service also has
  `tests/<service>/test_<service>_api.py` (real JWTs and the real routers through
  `tests/support/http.py`: `api_client`, `principal`, `bound_sessionmaker`) and
  `test_<service>_filters.py` (`exercise_filter` runs every filter field against the database,
  `assert_dto_parity` and `assert_ordering_documented` guard the filter↔DTO and `order_by`
  contracts). Add an API test for every new endpoint or PATCH/PUT conversion. Test module
  basenames must be unique across `tests/`, hence the service prefix.
- A service-layer change (new DTO field with a default, refactored service, renamed internals)
  must leave every contract test green **without regenerating anything** — if one fails, the
  change leaked into the API. Renaming or removing a DTO field a schema reads, or adding a
  required DTO field a request schema cannot fill, fails by design.
- A released version is frozen: never "fix" a failing contract test by regenerating its snapshot.
  A deliberate change is a new `v<N+1>`; only pilot/pre-release work may regenerate with
  `UPDATE_CONTRACTS=1 uv run pytest tests/contract` and must review the resulting file diff.

## Page reads

- **A page reads its bounded data in one request.** v1 is the CRUD of one resource for the
  administration; what a screen shows is a v2+ read model joined on the server, never an N+1 on the
  client (a request per row, per name, per location).
- **Bounded means bounded by the product, not by today's data.** A list that grows with users or time
  (members of a collective, places, journals, events) is paged on the server (keyset for windows) and
  sorted and filtered there, in the repository. The client never sorts or filters a page it was given
  as if it were the whole list; a client-side order is a personal preference over a list that is known
  to be complete and small.
- Service-specific read models: `src/event/AGENTS.md` (page aggregates, windows, visibility).

## Code style

- Domain exceptions live in `<service>/exc/` (or the older `exceptions/` in `user`) as plain
  exception classes, translated to HTTP at the API boundary.
- Reference/lookup tables (event status, event type, ...) are small seeded tables
  (`SmallSerialMixin`, e.g. `EventStatusORM`) with an FK column on the owning row — **not** native
  Postgres `ENUM` types — because they're painful to extend via migration. `notify`'s
  `TransportTypeEnum` is a deliberate, documented exception (mapped to a real Postgres `ENUM`); if
  you're adding a new fixed vocabulary, default to the reference-table pattern unless you have as
  strong a reason as that one.
- Existing tables are generally not altered for a new cross-cutting concern; prefer a new table
  (see the calendar-subscription feature: new tables only, FKs added wherever the referenced table
  lives in the same DB, `ondelete="NO ACTION"`/`"SET NULL"` as appropriate, no FK across a service
  boundary — a projected/foreign id column stays a raw UUID).
- Do not run `ruff format` or `ruff check --select I --fix` over a package: the code is not
  format-clean, and it rewrites files unrelated to the change. Edit only the lines you change.
- **No explanatory comment blocks.** Do not narrate the reasoning behind a change, the bug it
  fixes, or alternatives you considered — that belongs in the commit message or chat response, not
  the file. Default to zero comments. If something is genuinely non-obvious, one short line (not a
  paragraph, not a bulleted list) is the max — and only for the *why* (constraint, invariant), never
  the *what* the code already says.

## Changelog

The in-app changelog («Что нового») is for the users of the app, in plain Russian, with nothing
technical: the `release` skill has the rules and the format.

## Commit conventions

- **Conventional Commits** (`type(scope): subject`, e.g. `fix(event): ...`, `feat(user): ...`,
  `chore(frontend): ...`) — confirmed by `git log`, this is the convention actually in use. Pick
  the type that matches what changed (bug fix → `fix`, new capability → `feat`, no-behavior-change
  reshuffle → `refactor`).
- Single-author repo; only commit when asked, or as the natural conclusion of a scoped, approved
  chunk of work. Group related changes into one coherent commit; split unrelated changes even if
  they landed in the same session.
- Never `--amend`, never force-push, never skip hooks (`--no-verify`) unless explicitly told to.

## Verification workflow

- **The FastAPI app cannot be imported standalone in a fresh interpreter across services** —
  importing `aef.main` (or two services' `models` together, e.g. `event.models` +
  `profile.models`) raises `sqlalchemy.exc.InvalidRequestError: Table '...' is already defined`
  (shared `Base.metadata`, import-order sensitive on tables like `person`/`organization`/
  `location` that multiple services declare). This is environmental, not a code bug. To smoke-test
  a single service without booting the whole app, import **one service tree per interpreter**,
  e.g. `cd src && ../.venv/Scripts/python.exe -c "import event.service.participation"`. Use
  `python -m py_compile <files>` for a pure syntax check.
- Backend checks: `uv run pytest`, `uv run ruff check .`, `uv run basedpyright`.
  `tests/conftest.py` sets defaults (`os.environ.setdefault`, so a real env var wins) before any
  import: `DB_DBMS=postgres` on `localhost:5433`, `MONOLITH=true`, `IN_MEMORY_BROKER=true`,
  `GEO_LIVE_FETCH=false` and dummy S3 credentials. Only tests that request the session fixture
  `test_database` need Docker: it starts `docker-compose.test.yml` (PostGIS) and migrates every
  service database (geo, notify, bot and the event location test do; unit tests, `tests/core` and
  `tests/contract` do not). New tests should not need a database unless they exercise SQL.
- **Lint and type-check are clean and stay clean.** `uv run ruff check .` ends with "All checks passed!"
  (`[tool.ruff.lint]` selects `E, F, I, UP, B, SIM, C4, RUF, ASYNC, N`) and `uv run basedpyright`
  (`typeCheckingMode = "strict"`, whole repo: `src/`, `tests/`, `migrations/`, `scripts/`) reports 0
  errors with an empty `.basedpyright/baseline.json`. A new finding is a regression of your change:
  fix it, do not baseline it. Where a suppression is the honest answer, keep it narrow:
  - a systematic false positive goes into `pyproject.toml` with a comment saying why (FastAPI `Depends`
    as a B008 immutable call, the Cyrillic look-alikes in `allowed-confusables`, the relaxed
    `executionEnvironments` for `tests` and `migrations`, `reportMissingTypeStubs` for packages without
    stubs, generated files exempt from E501);
  - a single place gets `# noqa: CODE` or `# pyright: ignore[oneRule]` plus a short reason when a third
    party fixes the shape (pydantic field defaults and `Constants` of fastapi-filter, aiogram's
    `start_polling`, faststream's overloaded `subscriber`); never a bare ignore, never `# type: ignore`.
  - `uv run basedpyright` rewrites the baseline file when findings disappear; commit that rewrite.
    Run it in a fully synced environment (`uv sync --all-groups`), a partial venv invents "unknown
    type" findings from unresolved imports.
- **`ruff --fix` is not blindly safe here, even for "safe" fixes** — two of its rules have
    already produced real regressions once, caught only by re-running `basedpyright` afterward:
    `N805` renames a `@declared_attr` method's first parameter `cls` → `self` (SQLAlchemy's
    declarative-attribute convention genuinely wants `cls` there — this isn't a real instance
    method; see `core/database/sqlalchemy/mixins/models.py` and `geo/models/spot.py`, both now
    `# noqa: N805`), and `UP046`/`UP047` (the PEP 695 `class Foo[T]`/`def f[T]` rewrite) can drop
    an existing `TypeVar` bound if the original bound lived on a *different* module-level
    `TypeVar` than the one actually substituted in (`core/broker/rpc.py`'s `rpc_respond` lost its
    implicit `bound=BaseModel` this way). After any `ruff check --fix` that touches rule categories
    beyond plain `E/F/I`, re-run `basedpyright` before trusting the result — ruff's lints don't
    know this codebase's SQLAlchemy/pydantic conventions, only Python's.
- After adding/changing a migration: `uv run alembic -n <service> upgrade head` against the local
  dev Postgres (`docker compose up -d pg`).
- Frontend (submodule): `npx vue-tsc --noEmit`, `npx eslint <files>`, `npx vitest run`; regenerate the API client
  with `npm run generate` (fetches the schema from a running backend, then runs Orval) after a
  backend contract change — don't hand-edit the generated client as a substitute for regenerating
  it, only as a stopgap when the backend isn't runnable.

## Where things are documented

- Per service, loaded when working in its folder: `src/profile/AGENTS.md`, `src/event/AGENTS.md`,
  `src/geo/AGENTS.md`, `src/bot/AGENTS.md`, `src/notify/AGENTS.md` (also `ROADMAP.md`,
  `TECH_TASK.md`), `src/user/AGENTS.md`, `src/org/AGENTS.md`; deployment and the proxy:
  `docker/AGENTS.md`; the frontend and its design code: `frontend/AGENTS.md` (the submodule). Each has a
  `CLAUDE.md` that imports it.
- Decisions and their reasons: `docs/adr/`; operations: `docs/runbook/`; `docs/threat-model.md`.
- Procedures, as skills in `.claude/skills/`: `release` (version, changelog), `new-service`,
  `new-encrypted-field`, `new-notification-type`, `new-todo-kind`.
- This file holds process and cross-service convention only. A rule about one service goes to that
  service's file; the reasoning behind a rule goes to an ADR or the commit message; a step-by-step
  procedure goes to a skill. A rule states where it applies and where it does not.
