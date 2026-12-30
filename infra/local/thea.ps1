<#
.SYNOPSIS
  Runs all of THEA in the background, with or without the app open.

.DESCRIPTION
    start          start the databases, agent, voice and vision services and web app, hidden, and keep them running
    stop           stop the agent, voice and vision services and web app (the databases stay up)
    restart        stop, then start: after a change to the code or .env
    status         show what's running
    autostart-on   start by itself when you sign in to Windows
    autostart-off  don't

    'signed-in' is what the Startup folder runs: start, and THEA reports in out loud.

  It runs as you, not as a Windows service: a service can't reach your microphone and speakers.
  Everything listens on 127.0.0.1 only. Logs: %LOCALAPPDATA%\thea\logs.
#>
param(
    [Parameter(Position = 0)]
    [ValidateSet('start', 'stop', 'restart', 'status', 'autostart-on', 'autostart-off', 'signed-in', 'watch')]
    [string]$Action = 'status',

    # When you signed in, passed from 'signed-in' to 'watch', so THEA knows to say hello.
    [ValidatePattern('^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)?$')]
    [string]$SignedInAt = ''
)

$ErrorActionPreference = 'Stop'

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$Home_    = Join-Path $env:LOCALAPPDATA 'thea'
$Logs     = Join-Path $Home_ 'logs'
$Pids     = Join-Path $Home_ 'run'
$Shortcut = Join-Path ([Environment]::GetFolderPath('Startup')) 'THEA.lnk'
$Python   = Join-Path $RepoRoot '.venv\Scripts\python.exe'
$Shell    = Join-Path $PSHOME 'powershell.exe'
$Watch    = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`""

$Parts = @(
    @{ Name = 'agent'; Port = 8000; Dir = $RepoRoot; Exe = $Python
       Args = '-m uvicorn thea_agent.main:app --host 127.0.0.1 --port 8000' }
    @{ Name = 'voice'; Port = 8010; Dir = $RepoRoot; Exe = $Python
       Args = '-m uvicorn thea_voice.main:app --host 127.0.0.1 --port 8010' }
    # Her eyes: the camera stays closed until she's asked to open them (ADR 0035).
    @{ Name = 'vision'; Port = 8020; Dir = $RepoRoot; Exe = $Python
       Args = '-m uvicorn thea_vision.main:app --host 127.0.0.1 --port 8020' }
    @{ Name = 'web'; Port = 3000; Dir = (Join-Path $RepoRoot 'apps\web'); Exe = 'node.exe'
       Args = 'node_modules\next\dist\bin\next start --hostname 127.0.0.1 --port 3000' }
)

function Test-Port([int]$Port) {
    $c = New-Object System.Net.Sockets.TcpClient
    try { $c.Connect('127.0.0.1', $Port); return $true } catch { return $false } finally { $c.Close() }
}

function Save-Process([string]$Name, $Process) {
    # The start time too: Windows hands a finished process's id to the next one.
    Set-Content -Path (Join-Path $Pids "$Name.pid") -Value "$($Process.Id) $($Process.StartTime.Ticks)" -Encoding ascii
}

function Get-Saved([string]$Name) {
    $file = Join-Path $Pids "$Name.pid"
    if (-not (Test-Path $file)) { return $null }
    $id, $ticks = (Get-Content $file -TotalCount 1) -split ' '
    $p = Get-Process -Id ([int]$id) -ErrorAction SilentlyContinue
    if ($p -and "$($p.StartTime.Ticks)" -eq $ticks) { return $p }
    return $null
}

function Stop-Saved([string]$Name) {
    $p = Get-Saved $Name
    if ($p) {
        Write-Host "Stopping $Name"
        $null = & cmd.exe /c "taskkill /PID $($p.Id) /T /F 2>nul"
    }
    Remove-Item (Join-Path $Pids "$Name.pid") -Force -ErrorAction SilentlyContinue
}

function Start-Part($Part) {
    $log = Join-Path $Logs $Part.Name
    foreach ($end in 'out', 'err') {
        if (Test-Path "$log.$end.log") { Move-Item "$log.$end.log" "$log.$end.previous.log" -Force }
    }
    $p = Start-Process -FilePath $Part.Exe -ArgumentList $Part.Args -WorkingDirectory $Part.Dir -WindowStyle Hidden `
        -RedirectStandardOutput "$log.out.log" -RedirectStandardError "$log.err.log" -PassThru
    Save-Process $Part.Name $p
}

function Watch-Parts {
    if ($SignedInAt) { $env:THEA_SIGNED_IN_AT = $SignedInAt }  # the agent greets once per sign-in, however often it starts
    # What goes wrong with the databases is written down, but doesn't keep her from starting.
    try { & (Join-Path $PSScriptRoot 'dev-services.ps1') start *> (Join-Path $Logs 'databases.log') }
    catch { Add-Content -Path (Join-Path $Logs 'databases.log') -Value "$_" -Encoding utf8 }
    $next = @{}; $wait = @{}
    while ($true) {
        foreach ($part in $Parts) {
            $n = $part.Name
            if ((Get-Saved $n) -or (Test-Port $part.Port)) { continue }
            if ($next[$n] -and (Get-Date) -lt $next[$n]) { continue }
            Start-Part $part
            # One that keeps failing is tried less and less often, up to every five minutes.
            $wait[$n] = if ($next[$n] -and (Get-Date) -lt $next[$n].AddMinutes(10)) { [Math]::Min(300, $wait[$n] * 2) } else { 10 }
            $next[$n] = (Get-Date).AddSeconds($wait[$n])
        }
        Start-Sleep -Seconds 5
    }
}

function Start-All {
    New-Item -ItemType Directory -Force $Logs, $Pids | Out-Null
    if (Get-Saved 'watch') { Write-Host 'Already running.' }
    else {
        # Created by Windows itself, so it outlives the window or tool this was typed in.
        $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine = "`"$Shell`" $Watch watch$(if ($SignedInAt) { " -SignedInAt $SignedInAt" })"; CurrentDirectory = $RepoRoot
            ProcessStartupInformation = (New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 })
        }
        if ($r.ReturnValue -ne 0) { throw "Couldn't start it (Win32_Process.Create returned $($r.ReturnValue))" }
        Save-Process 'watch' (Get-Process -Id $r.ProcessId)
    }
    $deadline = (Get-Date).AddSeconds(60)
    while (($Parts | Where-Object { -not (Test-Port $_.Port) }) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
    Show-Status
}

function Stop-All {
    Stop-Saved 'watch'  # first, or it starts them again
    foreach ($part in $Parts) { Stop-Saved $part.Name }
}

function Show-Status {
    foreach ($part in $Parts) {
        $up = if (Test-Port $part.Port) { 'UP' } else { "down (see $Logs\$($part.Name).err.log)" }
        Write-Host ('{0,-6} 127.0.0.1:{1}  {2}' -f $part.Name, $part.Port, $up)
    }
    Write-Host ('Kept running: {0}. Starts when you sign in: {1}.' -f $(if (Get-Saved 'watch') { 'yes' } else { 'no' }),
        $(if (Test-Path $Shortcut) { 'yes' } else { 'no' }))
}

switch ($Action) {
    'start'   { Start-All }
    'stop'    { Stop-All; Show-Status }
    'restart' { Stop-All; Start-All }
    'status'  { Show-Status }
    'watch'   { Watch-Parts }
    'signed-in' { $SignedInAt = [DateTime]::UtcNow.ToString('yyyy-MM-ddTHH:mm:ssZ'); Start-All }
    'autostart-on' {
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($Shortcut)
        $link.TargetPath = $Shell; $link.Arguments = "$Watch signed-in"; $link.WorkingDirectory = $RepoRoot; $link.WindowStyle = 7
        $link.Save()
        Show-Status
    }
    'autostart-off' { if (Test-Path $Shortcut) { Remove-Item $Shortcut -Force }; Show-Status }
}
