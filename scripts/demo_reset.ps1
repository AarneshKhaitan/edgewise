<#
.SYNOPSIS
Snapshot or restore the prepared demo database (edgewise_demo). Development only.

.DESCRIPTION
  -Action snapshot   Save the current edgewise_demo as the baseline (do this once, when the demo
                     data is the way you want it).
  -Action reset      Drop edgewise_demo and restore the baseline exactly: same sessions, episodes,
                     explanations, datasets, backtests and ids. Use it between rehearsals and after a
                     failed run.

Stop the explanation worker (window 2) and the capture worker (window 3) before a reset: the
reset closes every open connection to the database. The API (window 1) reconnects on its own.

The baseline holds captured market data, so it lives outside the repository and is never
committed. Payload files written after the snapshot stay in the payload store, unreferenced and
harmless.

.EXAMPLE
.\scripts\demo_reset.ps1 -Action snapshot
.\scripts\demo_reset.ps1
#>
param(
    [ValidateSet("reset", "snapshot")]
    [string]$Action = "reset",
    [string]$Baseline = (Join-Path $env:USERPROFILE "Desktop\sc3040\demo-baseline\edgewise_demo-baseline.dump"),
    [string]$Database = "edgewise_demo"
)

$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
if (-not $env:COMPOSE_PROJECT_NAME) { $env:COMPOSE_PROJECT_NAME = "edgewise" }
$InContainer = "/tmp/edgewise-demo-baseline.dump"

function Invoke-Compose([string[]]$Arguments) {
    & docker compose @Arguments
    if ($LASTEXITCODE -ne 0) { throw "docker compose $($Arguments -join ' ') failed ($LASTEXITCODE)" }
}

function Invoke-Sql([string]$Db, [string]$Sql) {
    Invoke-Compose @("exec", "-T", "postgres", "psql", "-U", "postgres", "-d", $Db, "-v", "ON_ERROR_STOP=1", "-At", "-c", $Sql)
}

if ($Action -eq "snapshot") {
    New-Item -ItemType Directory -Force (Split-Path -Parent $Baseline) | Out-Null
    Invoke-Compose @("exec", "-T", "postgres", "pg_dump", "-U", "postgres", "-Fc", "-f", $InContainer, $Database)
    Invoke-Compose @("cp", "postgres:$InContainer", $Baseline)
    Invoke-Compose @("exec", "-T", "postgres", "rm", "-f", $InContainer)
    Write-Output "Baseline saved: $Baseline"
    exit 0
}

if (-not (Test-Path $Baseline)) {
    throw "No baseline at $Baseline. Run: .\scripts\demo_reset.ps1 -Action snapshot"
}
Invoke-Compose @("cp", $Baseline, "postgres:$InContainer")
Invoke-Sql "postgres" "DROP DATABASE IF EXISTS $Database WITH (FORCE)"
Invoke-Sql "postgres" "CREATE DATABASE $Database"
Invoke-Compose @("exec", "-T", "postgres", "pg_restore", "-U", "postgres", "-d", $Database, "--exit-on-error", $InContainer)
Invoke-Compose @("exec", "-T", "postgres", "rm", "-f", $InContainer)

$summary = "SELECT 'sessions ' || count(*) FILTER (WHERE origin = 'live') || ' live, ' || count(*) FILTER (WHERE origin = 'demo') || ' demo' FROM collection_sessions " +
    "UNION ALL SELECT 'episodes ' || count(*) FROM episodes " +
    "UNION ALL SELECT 'explanations done ' || count(*) FROM explanation_jobs WHERE state = 'done' AND run_id IS NULL " +
    "UNION ALL SELECT 'datasets ' || count(*) FROM eval_datasets " +
    "UNION ALL SELECT 'backtests ' || count(*) FROM backtest_runs " +
    "UNION ALL SELECT 'migration ' || version_num FROM alembic_version"
Write-Output "Restored $Database from $Baseline"
Invoke-Sql $Database $summary
