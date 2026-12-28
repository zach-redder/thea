# Development

## Prerequisites

| Tool | Why | Install (Windows) |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | Python 3.12 + every Python dependency | `winget install astral-sh.uv` |
| Node.js 22+ (with corepack) | Web app; pnpm comes via corepack | `winget install OpenJS.NodeJS.LTS` |
| [just](https://just.systems) | Task runner (optional; every recipe is a plain command) | `winget install Casey.Just` |
| [micromamba](https://mamba.readthedocs.io) | Native Postgres 16 + pgvector (no Docker) | `winget install Mamba.Micromamba` |
| .NET SDK 8+ | Garnet, the native Redis-compatible server | `winget install Microsoft.DotNet.SDK.8` |
| Docker (optional) | Full stack in containers; the home-server deploy path | `winget install Docker.DockerDesktop` |
| Rust, MSVC build tools with a Windows SDK | Only for `apps/desktop` | [tauri.app/start/prerequisites](https://tauri.app/start/prerequisites/) |

uv downloads Python 3.12 automatically (pinned in `.python-version`), and
corepack fetches the pnpm version pinned in `package.json`.

## First run

```bash
cp .env.example .env          # set THEA_API_TOKEN at minimum
just setup                    # uv sync + pnpm install
just services-up              # native Postgres :5433 + Garnet :6379, migrations applied
just agent                    # API on http://localhost:8000 (docs at /docs)
just web                      # UI on http://localhost:3000
```

`just services-up` needs no Docker, WSL or admin rights. It installs
Postgres 16 + pgvector (conda-forge, via micromamba) and Garnet on first run
and keeps everything under `%LOCALAPPDATA%\thea`. See
[ADR 0011](decisions/0011-native-dev-services.md). Also: `just services-down`,
`just services status|migrate|psql|reset`.

On a machine where Docker works, `just db` starts the same services in
containers (Postgres on 5432; change `DATABASE_URL`), and `just up` runs the
whole stack (add `--profile perception` for voice and vision).

## Running her in the background

```bash
just thea start          # databases, agent, voice and web, hidden, restarted if one falls over
just thea status         # also: stop, restart (after a change to the code or .env)
just thea autostart-on   # start when you sign in to Windows; autostart-off undoes it
```

She doesn't need the app or a terminal open: the app is the control panel, she is the services. It runs as you
rather than as a Windows service, because a service can't reach the microphone. Logs: `%LOCALAPPDATA%\thea\logs`.
Build the web app first (`corepack pnpm --filter web build`).

With autostart on she reports in out loud after you sign in. To hear it without signing in again:
`just thea stop`, then `just thea signed-in`.

## Everyday commands

| Command | Does |
|---|---|
| `just lint` | ruff, ruff format check, mypy (strict), ESLint, tsc |
| `just test` | pytest across every service and package |
| `just fmt` | Auto-format Python and TypeScript |
| `just gen-schema` | Regenerate migrations and models from `THEA DB.xlsx` |
| `just check-schema` | Fail if migrations are stale relative to the workbook |
| `just seed` | Write your personal seed SQL (gitignored) |

Without `just`, run the commands shown in the `justfile`. They're plain
`uv`, `pnpm` and `docker` calls.

## Workspaces

- **Python:** one `uv` workspace (root `pyproject.toml`) with members
  `services/*` and `packages/*`. There's one lockfile (`uv.lock`) and one
  `.venv`. Workspace packages depend on each other with
  `{ workspace = true }` sources.
  - `uv run --package thea-agent ...` runs inside a member.
  - `uv add --package thea-agent httpx` adds a dependency to it.
- **JavaScript:** one pnpm workspace (`pnpm-workspace.yaml`, `apps/*`) with one
  lockfile. Use `pnpm --filter web <script>` to target an app.

## Adding things

- **A Python service:**
  1. Copy the shape of `services/home`: a `pyproject.toml` with a `src/`
     layout, a `thea_<name>` package, a `/health` endpoint with a test, and a
     Dockerfile.
  2. Add the package to `known-first-party` and `mypy_path` in the root
     `pyproject.toml`.
  3. Add a compose service.
- **A message between services:** add the model to `packages/thea-contracts`
  first, then the producer, then the consumer.
- **A tool for THEA:** add a row to `thea.tools` (and `thea.integrations` if it
  needs credentials), then register a handler in `thea_agent/tools/`. Prefer
  an existing MCP server over writing a native tool.
- **A table or column:** edit `THEA DB.xlsx`, run `just gen-schema`, and commit
  the generated files. Never hand-edit migrations or models.

## Testing

- Every service has at least a `/health` test. New behavior comes with tests
  (red → green → refactor).
- Tests live in `<project>/tests/`. pytest runs them with
  `--import-mode=importlib`, so the same file name can exist in several
  projects.
- Use FastAPI's `TestClient` with `dependency_overrides` for settings (see
  `services/agent/tests/test_api.py`).

## CI

`.github/workflows/ci.yml` runs on every push and PR:
- **Python:** ruff, format check, mypy, pytest
- **Web:** ESLint, tsc, `next build`
- **Docker:** `compose config`, and building the agent, home, web and migrate
  images

The schema drift check can't run in CI, because the workbook never leaves your
machine. Run `just check-schema` before committing schema work.

## Releases

All of THEA has one version number, and [CHANGELOG.md](../CHANGELOG.md) says what's in it. A test fails when a part
disagrees. The running version is at the bottom of Settings and in `/health`.

1. Add a section to the changelog: `## 0.3.0 (2027-01-15)`. Write what changed for Zach, not for the code.
2. `just release 0.3.0` writes the number everywhere, lock files included.
3. `uv sync --all-packages --extra schema --extra stt --extra room --extra camera` with THEA stopped, then lint, tests and the web build.
4. Commit, `git tag -a v0.3.0 -m "THEA 0.3.0"`, and push both.

New abilities raise the middle number, fixes the last one. The workbook's `thea.config.version` is Zach's own note
and isn't used.

## Deploying

See [`infra/deploy/README.md`](../infra/deploy/README.md).
