# 0011: Native Postgres and Garnet for local development (no Docker on the dev PC)

**Status:** accepted (2026-12-23).

## Context

The development PC (Windows 11 Home) can't run Docker. Docker Desktop on Home
needs WSL2, and WSL2 can't be installed: Windows fails to enable the
`VirtualMachinePlatform` feature (DISM `ERROR_BADDB`, a corrupt component
store). A BIOS change and repair attempts didn't fix it, and more time on it
isn't worth it. Podman and Rancher Desktop need the same virtualization layer.

Phase 1 needs a real Postgres with pgvector and a Redis for development and for
repository tests, which must use a real database rather than mocks
([implementation-plan.md](../implementation-plan.md)).

## Decision

On the dev PC, run the data services as native Windows processes, managed by
`infra/local/dev-services.ps1` (`just services-up` / `services-down`):

- **PostgreSQL 16 + pgvector 0.8** from conda-forge, installed with micromamba
  into `%LOCALAPPDATA%\thea\pgenv` (`infra/local/environment.yml`). Same major
  versions as `docker-compose.yml`. It listens on **127.0.0.1:5433**, because
  the PC already runs an unrelated PostgreSQL 18 service on 5432.
- **Garnet** (Microsoft's open-source, Redis-protocol-compatible server, a .NET
  global tool) on 127.0.0.1:6379. The agent's `redis-py` client is unchanged.
  Working memory is disposable ([memory.md](../memory.md)), so Garnet runs
  without persistence.
- Migrations are applied by the script with `psql`, recorded in
  `public.schema_migrations` because the generated SQL isn't re-runnable.
- Tests use the same servers through `THEA_TEST_DATABASE_URL` /
  `THEA_TEST_REDIS_URL`. Fixtures create a throwaway `thea_test` database,
  apply the migrations and drop it afterwards. Tests that need them are marked
  `integration` and skip cleanly when the servers aren't reachable. CI provides
  them as GitHub Actions service containers.

Docker and `docker-compose.yml` stay as the deployment path for the Linux home
server (Phase 4); nothing in the services depends on how Postgres or Redis was
started.

## Consequences

- No admin rights, virtualization or WSL needed. Start-up takes seconds.
- Garnet isn't Redis. It doesn't do keyspace notifications, so session-idle
  detection (Phase 2) uses a scheduler sweep, which the plan already allows.
  Stick to common commands (strings, lists, hashes, TTL, pipelines).
- Two ways to run Postgres locally (native here, Docker on the server). Both
  use the same migrations and the same `DATABASE_URL` shape; only the port
  differs.
- If WSL2 ever works on this PC, `just db` (Docker) still works unchanged.
