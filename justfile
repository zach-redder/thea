# THEA task runner -- https://just.systems (winget install Casey.Just)
# Run `just` to list recipes.

set windows-shell := ["powershell.exe", "-NoLogo", "-Command"]

default:
    @just --list

# Install every Python and JS dependency
setup:
    uv sync --all-packages --extra schema --extra stt --extra room --extra camera
    corepack pnpm install

# Run the agent API with hot reload (http://localhost:8000/docs)
agent:
    uv run --package thea-agent uvicorn thea_agent.main:app --reload --port 8000

# Run the voice service: her speech and hearing (first start downloads the ~1.6 GB speech model)
voice:
    uv run --package thea-voice uvicorn thea_voice.main:app --port 8010

# Run the vision service: the webcam, for when she may see the room (ADR 0035)
vision:
    uv run --package thea-vision uvicorn thea_vision.main:app --port 8020

# Download the 35 MB model that finds people in the webcam's picture
eyes-model:
    uv run python services/vision/scripts/get_model.py

# Three minutes at the webcam: can it tell which monitor you look at? (docs/focus.md)
try-gaze:
    uv run --no-sync --with mediapipe==0.10.21 python services/vision/scripts/try_gaze.py

# Download the 25 MB model that tells voices apart, for the computer with the room microphone (ADR 0019)
voice-model:
    uv run python services/voice/scripts/get_speaker_model.py
    uv run python services/voice/scripts/get_backup_voice.py

# A pretend Home Assistant on :8123 (HOME_ASSISTANT_URL=http://127.0.0.1:8123, HOME_ASSISTANT_TOKEN=fake-home)
fake-home:
    uv run uvicorn fake_home_assistant:app --app-dir services/agent/tests --port 8123

# Run the web UI (http://localhost:3000)
web:
    corepack pnpm --filter web dev

# Native Postgres (127.0.0.1:5433) + Garnet/Redis (6379), migrations applied. No Docker. (ADR 0011)
services-up:
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/dev-services.ps1 start

# THEA in the background: start | stop | restart | status | autostart-on | autostart-off | signed-in
thea action="status":
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/thea.ps1 {{action}}

# Stop the native Postgres and Garnet
services-down:
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/dev-services.ps1 stop

# Native services: status | migrate | psql | reset (reset DELETES local data)
services action="status":
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/dev-services.ps1 {{action}}

# Start Postgres + Redis and apply migrations in Docker (home server / machines with Docker)
db:
    docker compose up -d postgres redis migrate

# Full local stack in Docker (add --profile perception for voice/vision)
up *args:
    docker compose up --build {{args}}

# Lint, typecheck and format-check everything
lint:
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy services packages
    corepack pnpm --filter web lint
    corepack pnpm --filter web typecheck

# Run every test suite
test:
    uv run pytest
    corepack pnpm --filter web test

# Auto-fix formatting
fmt:
    uv run ruff check --fix .
    uv run ruff format .
    corepack pnpm --filter web format

# Which version this is; with a number, write it everywhere (docs/development.md#releases)
release *version:
    uv run python infra/release.py {{version}}

# Check the desktop app: formatting, clippy, tests (needs Rust)
desktop-test:
    cargo fmt --manifest-path apps/desktop/Cargo.toml --all --check
    cargo clippy --manifest-path apps/desktop/Cargo.toml --workspace --all-targets --locked -- -D warnings
    cargo test --manifest-path apps/desktop/Cargo.toml --workspace --locked

# Run the desktop app
desktop-dev:
    corepack pnpm --filter desktop exec tauri dev

# Build the desktop installer (apps/desktop/target/release/bundle/nsis/)
desktop-build:
    corepack pnpm --filter desktop exec tauri build

# Regenerate migrations and models from THEA DB.xlsx
gen-schema:
    uv run python packages/thea-db/scripts/generate_migrations.py
    uv run python packages/thea-db/scripts/generate_models.py

# Fail if migrations are out of date with THEA DB.xlsx
check-schema:
    uv run python packages/thea-db/scripts/generate_migrations.py --check

# Extract personal seed data from THEA DB.xlsx (gitignored). --skip-invalid-json loads around bad JSON cells.
seed *flags:
    uv run python packages/thea-db/seed/import_from_sheet.py {{flags}}

# Check the database holds exactly the workbook's data, value by value (prints locations, never values)
seed-verify:
    uv run python packages/thea-db/seed/verify_against_sheet.py

# Rebuild the native `thea` database: migrate, seed from THEA DB.xlsx, verify. Wipes its data.
db-rebuild *flags:
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/dev-services.ps1 recreate
    uv run python packages/thea-db/seed/import_from_sheet.py {{flags}}
    powershell -NoProfile -ExecutionPolicy Bypass -File infra/local/dev-services.ps1 load-seed
    uv run python packages/thea-db/seed/verify_against_sheet.py
