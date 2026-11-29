# Deployment: compose, Traefik, outage pages

Read with the root `AGENTS.md`, which holds the cross-service conventions. The deployment modes and profiles are summarised there; this file is the proxy and the deploy script.

## Outage and maintenance

- **Outage and maintenance pages are Traefik's job, in three layers** (all covered by
  `tests/contract/test_compose_proxy.py` and the Docker tests in `tests/proxy/`):
  1. A container that runs but fails its probe: Traefik probes `/<service>/v1/health` itself
     (`loadbalancer.healthcheck.*` labels, 3 s, 1 s once unhealthy) and each router points at
     `<service>-guarded@file`, a `failover` service in `docker/traefik/dynamic/failover.yml` whose
     fallback is `outage@docker`. `--providers.docker.allowEmptyServices=true` keeps the router of
     an unhealthy container alive, and a failover needs every descendant probed, so the fallback
     has its own `/healthz` probe.
  2. A container that is stopped or removed: its router disappears, so the priority-1 `outage`
     router (every service prefix on the API host, and the frontend host) answers instead.
  3. Planned work: `scripts/deploy.sh maintenance on|off|status` starts the `maintenance` container
     (profile `maintenance`), whose priority-1000000 router answers every API-host request.
  The pages (`docker/status/`) are nginx behind envsubst: HTML for browsers, JSON
  `{status: "unavailable"|"maintenance", message, retry_after}` for the SPA, status 503 with
  `Retry-After`, and CORS headers for the known origins, because a CORS-less body is invisible to
  the browser. Do not replace the failover with an `errors` middleware by status: the apps return
  503 on purpose (`WEBPUSH_NOT_CONFIGURED`, `TELEGRAM_BOT_NOT_CONFIGURED`) and only the failover
  tells Traefik's "no healthy server" from the app's own 503. A container that is just starting can
  answer 500 for up to one probe interval; a planned deploy hides that behind the maintenance mode.
  A new routed service needs the healthcheck labels, a `<service>-guarded` entry and its prefix in
  the `outage` rule.
- `scripts/deploy.sh` builds the images while the old version still serves, switches the
  maintenance mode on, removes the other mode's containers, runs `up -d --wait`, and lifts the
  mode; if anything fails after it went on, it stays on. `--no-maintenance` and
  `--keep-maintenance` change that. Without `--mode` the mode and the extra profiles are whatever
  compose itself resolves from `COMPOSE_PROFILES` (shell or `.env`), so the script never
  overrides them; a bot or `kafka-ui` that is already running is left alone. The Docker tests need local images (`PROXY_TEST_TRAEFIK_IMAGE`,
  `PROXY_TEST_NGINX_IMAGE`) and skip themselves without them; they never pull.
