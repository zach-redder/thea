<#
.SYNOPSIS
  Native (no Docker) Postgres + pgvector and Redis-compatible Garnet for local dev.

.DESCRIPTION
  Docker can't run on the dev PC (no working WSL2), so local development uses
  native Windows processes instead. See docs/decisions/0011-native-dev-services.md.

    setup    install the Postgres env (micromamba) and Garnet (dotnet tool), initdb
    start    start Postgres (localhost:5433) and Garnet (localhost:6379), then migrate
    stop     stop both
    status   show what's running
    migrate  apply packages/thea-db/migrations/*.sql not yet applied (fails if an applied one changed)
    recreate drop and recreate the `thea` database, then migrate (DESTROYS ITS DATA)
    load-seed load packages/thea-db/seed/local_seed.sql into the `thea` database
    reset    stop, delete the database cluster, set it up again (DESTROYS LOCAL DATA)
    psql     open psql against the thea database

  Everything lives under %LOCALAPPDATA%\thea (outside the repo). Binds to
  127.0.0.1 only. Credentials match .env.example (thea/thea, db "thea").
  Port 5433, not 5432: this PC already runs a PostgreSQL 18 service on 5432.
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('setup', 'start', 'stop', 'status', 'migrate', 'recreate', 'load-seed', 'reset', 'psql')]
    [string]$Action = 'status'
)

$ErrorActionPreference = 'Stop'

$RepoRoot   = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Home_      = Join-Path $env:LOCALAPPDATA 'thea'
$PgEnv      = Join-Path $Home_ 'pgenv'
$PgBin      = Join-Path $PgEnv 'Library\bin'
$PgData     = Join-Path $Home_ 'pgdata'
$PgLog      = Join-Path $Home_ 'postgres.log'
$GarnetLog  = Join-Path $Home_ 'garnet.log'
$GarnetPid  = Join-Path $Home_ 'garnet.pid'
$Migrations = Join-Path $RepoRoot 'packages\thea-db\migrations'
$EnvFile    = Join-Path $PSScriptRoot 'environment.yml'

$PgUser = 'thea'; $PgPassword = 'thea'; $PgDb = 'thea'; $PgPort = 5433
$RedisPort = 6379

function Find-Exe([string]$Name, [string[]]$Extra) {
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in $Extra) { if (Test-Path $p) { return $p } }
    return $null
}

function Get-Micromamba {
    $mm = Find-Exe 'micromamba' @(Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Mamba.Micromamba*\micromamba.exe" -ErrorAction SilentlyContinue | ForEach-Object FullName)
    if (-not $mm) { throw 'micromamba not found. Run: winget install --id Mamba.Micromamba -e --scope user' }
    return $mm
}

function Get-Garnet {
    $g = Find-Exe 'garnet-server' @("$env:USERPROFILE\.dotnet\tools\garnet-server.exe")
    if (-not $g) { throw 'garnet-server not found. Run: dotnet tool install -g garnet-server' }
    return $g
}

function Invoke-Pg([string]$Exe, [string[]]$PgArgs) {
    & (Join-Path $PgBin $Exe) @PgArgs
    if ($LASTEXITCODE -ne 0) { throw "$Exe failed (exit $LASTEXITCODE)" }
}

function Start-Detached([string]$Exe, [string]$CommandArgs) {
    # Win32_Process.Create starts the process with no inherited handles. Start-Process
    # (with redirects) or & would let the long-lived server inherit this script's
    # stdout pipe, so anything capturing our output would hang until the server exits.
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
        CommandLine      = "`"$Exe`" $CommandArgs"
        CurrentDirectory = $Home_
    }
    if ($r.ReturnValue -ne 0) { throw "Failed to start $Exe (Win32_Process.Create returned $($r.ReturnValue))" }
    return $r.ProcessId
}

function Wait-Until([scriptblock]$Condition, [int]$Seconds, [string]$Message) {
    $deadline = (Get-Date).AddSeconds($Seconds)
    while (-not (& $Condition)) {
        if ((Get-Date) -gt $deadline) { throw $Message }
        Start-Sleep -Milliseconds 250
    }
}

function Test-Postgres {
    & (Join-Path $PgBin 'pg_isready.exe') -h 127.0.0.1 -p $PgPort -U $PgUser -q
    return ($LASTEXITCODE -eq 0)
}

function Test-Port([int]$Port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $Port); return $true } catch { return $false } finally { $c.Close() }
}

function Invoke-Psql([string[]]$PsqlArgs, [string]$Db = $PgDb) {
    $env:PGPASSWORD = $PgPassword
    $env:PGOPTIONS = '-c client_min_messages=warning'
    & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U $PgUser -d $Db -v ON_ERROR_STOP=1 -q @PsqlArgs
    if ($LASTEXITCODE -ne 0) { throw "psql failed (exit $LASTEXITCODE)" }
}

function Install-Env {
    New-Item -ItemType Directory -Force $Home_ | Out-Null
    if (-not (Test-Path (Join-Path $PgBin 'pg_ctl.exe'))) {
        Write-Host 'Installing Postgres 16 + pgvector (conda-forge)...'
        & (Get-Micromamba) create -y -p $PgEnv -f $EnvFile
        if ($LASTEXITCODE -ne 0) { throw 'micromamba create failed' }
    }
    if (-not (Find-Exe 'garnet-server' @("$env:USERPROFILE\.dotnet\tools\garnet-server.exe"))) {
        Write-Host 'Installing Garnet (Redis-compatible)...'
        dotnet tool install -g garnet-server
    }
    if (-not (Test-Path (Join-Path $PgData 'PG_VERSION'))) {
        Write-Host "Initialising database cluster in $PgData"
        $pw = Join-Path $Home_ 'pwfile.tmp'
        Set-Content -Path $pw -Value $PgPassword -NoNewline -Encoding ascii
        try {
            Invoke-Pg 'initdb.exe' @('-D', $PgData, '-U', $PgUser, '--pwfile', $pw, '-A', 'scram-sha-256', '-E', 'UTF8', '--locale=C')
        } finally { Remove-Item $pw -Force }
        # Local-only, UTC (docs/conventions.md).
        Add-Content -Path (Join-Path $PgData 'postgresql.conf') -Value @"

# --- THEA local dev ---
listen_addresses = 'localhost'   # both 127.0.0.1 and ::1, so 'localhost' URLs don't stall on IPv6
port = $PgPort
timezone = 'UTC'
log_timezone = 'UTC'
"@
    }
}

function Start-Services {
    Install-Env
    if (Test-Postgres) { Write-Host 'Postgres already running.' }
    else {
        Write-Host 'Starting Postgres...'
        $null = Start-Detached (Join-Path $PgBin 'pg_ctl.exe') "-D `"$PgData`" -l `"$PgLog`" start"
        Wait-Until { Test-Postgres } 60 "Postgres did not start; see $PgLog"
    }
    $env:PGPASSWORD = $PgPassword
    $exists = & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U $PgUser -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '$PgDb'"
    if ($exists -ne '1') { Invoke-Psql @('-c', "CREATE DATABASE $PgDb") 'postgres' }

    if (Test-Port $RedisPort) { Write-Host "Something already listens on $RedisPort (assuming Garnet/Redis)." }
    else {
        Write-Host 'Starting Garnet...'
        # Working memory is disposable (docs/memory.md), so no persistence; small memory footprint.
        $garnetPidValue = Start-Detached (Get-Garnet) "--port $RedisPort --bind 127.0.0.1 --memory 256m --index 16m --logger-level Warning"
        Set-Content -Path $GarnetPid -Value $garnetPidValue
        Wait-Until { Test-Port $RedisPort } 20 'Garnet did not start (run garnet-server by hand to see why)'
    }
    Invoke-Migrate
    Show-Status
}

function Stop-Services {
    if (Test-Path (Join-Path $PgData 'postmaster.pid')) {
        Write-Host 'Stopping Postgres...'
        & (Join-Path $PgBin 'pg_ctl.exe') -D $PgData -m fast -w stop | Out-Null
    }
    if (Test-Path $GarnetPid) {
        $id = [int](Get-Content $GarnetPid)
        $p = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($p) { Write-Host 'Stopping Garnet...'; Stop-Process -Id $id -Force }
        Remove-Item $GarnetPid -Force
    }
}

function Invoke-Migrate {
    # The generated migrations use plain CREATE TABLE, so track what's applied.
    # `just gen-schema` rewrites files in place: a changed, already-applied file means
    # the schema moved and the database must be rebuilt (just db-rebuild), not skipped.
    Invoke-Psql @('-c', 'CREATE TABLE IF NOT EXISTS public.schema_migrations (filename TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())')
    Invoke-Psql @('-c', 'ALTER TABLE public.schema_migrations ADD COLUMN IF NOT EXISTS checksum TEXT')
    $env:PGPASSWORD = $PgPassword
    $query = "SELECT filename || '|' || coalesce(checksum, '') FROM public.schema_migrations"
    $applied = @{}
    foreach ($line in @(& (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U $PgUser -d $PgDb -tAc $query)) {
        if ($line) { $parts = $line -split '\|', 2; $applied[$parts[0]] = $parts[1] }
    }
    $changed = @()
    foreach ($f in Get-ChildItem $Migrations -Filter '*.sql' | Sort-Object Name) {
        $sum = (Get-FileHash -Algorithm SHA256 $f.FullName).Hash.ToLower()
        if ($applied.ContainsKey($f.Name)) {
            if ($applied[$f.Name] -eq '') {
                Invoke-Psql @('-c', "UPDATE public.schema_migrations SET checksum = '$sum' WHERE filename = '$($f.Name)'")
            } elseif ($applied[$f.Name] -ne $sum) { $changed += $f.Name }
            continue
        }
        Write-Host "applying $($f.Name)"
        Invoke-Psql @('-1', '-f', $f.FullName)
        Invoke-Psql @('-c', "INSERT INTO public.schema_migrations (filename, checksum) VALUES ('$($f.Name)', '$sum')")
    }
    if ($changed.Count -gt 0) {
        throw "Migrations changed since they were applied: $($changed -join ', '). Rebuild the database: just db-rebuild"
    }
}

function Reset-Database {
    # Drops and recreates only the `thea` database (not the cluster), then migrates.
    if (-not (Test-Postgres)) { throw 'Postgres is not running. Run: just services-up' }
    Invoke-Psql @('-c', "DROP DATABASE IF EXISTS $PgDb WITH (FORCE)") 'postgres'
    Invoke-Psql @('-c', "CREATE DATABASE $PgDb") 'postgres'
    Invoke-Migrate
}

function Import-Seed {
    $seed = Join-Path $RepoRoot 'packages\thea-db\seed\local_seed.sql'
    if (-not (Test-Path $seed)) { throw 'No seed file. Run: just seed' }
    Write-Host 'loading local_seed.sql (one transaction)'
    Invoke-Psql @('-1', '-o', 'NUL', '-f', $seed)
}

function Show-Status {
    $pg = if (Test-Path (Join-Path $PgBin 'pg_isready.exe')) { Test-Postgres } else { $false }
    $rd = Test-Port $RedisPort
    Write-Host ("Postgres  127.0.0.1:{0}  {1}" -f $PgPort, $(if ($pg) { 'UP' } else { 'down' }))
    Write-Host ("Redis     127.0.0.1:{0}  {1}" -f $RedisPort, $(if ($rd) { 'UP (Garnet)' } else { 'down' }))
}

switch ($Action) {
    'setup'   { Install-Env; Write-Host 'Setup complete. Run: just services-up' }
    'start'   { Start-Services }
    'stop'    { Stop-Services; Show-Status }
    'status'  { Show-Status }
    'migrate' { Invoke-Migrate }
    'recreate' { Reset-Database }
    'load-seed' { Import-Seed }
    'reset'   { Stop-Services; if (Test-Path $PgData) { Remove-Item -Recurse -Force $PgData }; Start-Services }
    'psql'    { $env:PGPASSWORD = $PgPassword; & (Join-Path $PgBin 'psql.exe') -h 127.0.0.1 -p $PgPort -U $PgUser -d $PgDb }
}

