# DONE 2026-11-04 (kept as a record; running it again changes nothing: the old containers and volumes are gone).
# One-time move of newBikeService's Grafana stack into Infa (2026-11-04), keeping its history: metrics (Prometheus),
# logs (Loki), traces (Tempo) and Grafana's own data (admin password, alert states).
#
#   $env:DOCKER_CONTEXT = "remote"; $env:COMPOSE_PARALLEL_LIMIT = "1"
#   docker compose build                    # the infa/* images
#   .\move-observability.ps1                # stops + removes bs-alloy/prometheus/loki/tempo/grafana, copies the data
#   docker compose up -d                    # then newBikeService: docker compose up -d --build (README: Observability)
#
# Old volumes (bikeservice_bs-*-data) are only read and never deleted: delete them by hand once Infa looks right.
# A target volume that already holds files is skipped, so running the script again changes nothing.
param(
    [string]$Image = "alpine:3.22"
)
$ErrorActionPreference = "Stop"

# Not called "Docker": PowerShell names ignore case, so the function would call itself instead of docker.exe
function Invoke-Docker {
    $ErrorActionPreference = "Continue"   # judged by the exit code: Windows PowerShell 5.1 would stop on stderr text
    $out = docker @args 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "docker $($args -join ' ') failed:`n$($out -join "`n")" }
    return $out
}

$context = (Invoke-Docker context show) -join ""
Write-Host "Docker context: $context"
if (-not $env:COMPOSE_PARALLEL_LIMIT) { $env:COMPOSE_PARALLEL_LIMIT = "1" }
Set-Location $PSScriptRoot

# old volume (compose project bikeservice) -> new Infa volume, plus the Infa service that owns it
$moves = @(
    @{ From = "bikeservice_bs-prometheus-data"; To = "infa-prometheus-data"; Service = "infa-prometheus" },
    @{ From = "bikeservice_bs-loki-data";       To = "infa-loki-data";       Service = "infa-loki" },
    @{ From = "bikeservice_bs-tempo-data";      To = "infa-tempo-data";      Service = "infa-tempo" },
    @{ From = "bikeservice_bs-grafana-data";    To = "infa-grafana-data";    Service = "infa-grafana" }
)

# 1. the new containers and their volumes, created by compose but not started (bs-prometheus still holds port 9090)
Invoke-Docker compose create @($moves | ForEach-Object { $_.Service }) | Out-Null
Write-Host "Infa containers created (not started)."

# 2. the old observability containers: stopped, so their data is consistent, and removed (newBikeService no longer
#    defines them). bs-alloy has no data worth keeping (log positions under its old component names).
$existing = Invoke-Docker ps -a --format "{{.Names}}"
foreach ($name in "bs-alloy", "bs-grafana", "bs-tempo", "bs-loki", "bs-prometheus") {
    if ($existing -contains $name) {
        Invoke-Docker stop $name | Out-Null
        Invoke-Docker rm $name | Out-Null
        Write-Host "$name stopped and removed."
    }
}

# 3. copy the data, owners and modes kept (cp -a as root)
$volumes = Invoke-Docker volume ls --format "{{.Name}}"
# pulled first: its progress lines would mix into the answers below (2>&1)
Invoke-Docker pull -q $Image | Out-Null
foreach ($m in $moves) {
    if ($volumes -notcontains $m.From) { Write-Host "$($m.From): not found, skipped."; continue }
    # files, not entries: images put empty folders (Grafana plugins/, Loki rules/) into a new volume
    $count = Invoke-Docker run --rm -v "$($m.To):/to:ro" $Image sh -c "find /to -type f | wc -l" | Select-Object -Last 1
    if ([int]$count.Trim() -gt 0) { Write-Host "$($m.To): already holds data, skipped."; continue }
    Invoke-Docker run --rm -v "$($m.From):/from:ro" -v "$($m.To):/to" $Image sh -c "cp -a /from/. /to/" | Out-Null
    $size = Invoke-Docker run --rm -v "$($m.To):/to:ro" $Image du -sh /to | Select-Object -Last 1
    Write-Host "$($m.From) -> $($m.To): $($size.Split()[0])"
}

Write-Host "Done. Next: docker compose up -d   (then newBikeService: docker compose up -d --build)"
