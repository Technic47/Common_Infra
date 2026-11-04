# Setup of the shared S3 storage (infa-s3, Garage). Every step is safe to run again.
#
#   .\infa-s3.ps1 init                     # once after the first start: give the node its storage role
#   .\infa-s3.ps1 newkey                   # prints a fresh key pair for a project's .env (generated here, nothing sent)
#   .\infa-s3.ps1 project -Name bikeservice -Buckets bikeservice,bikeservice-glossary -EnvFile <project>\.env
#                                          # the project's key (S3_ACCESS_KEY / S3_SECRET_KEY from its .env) and buckets,
#                                          # that key may read and write only these buckets; the backup key (below) gets
#                                          # read access to them too
#   .\infa-s3.ps1 backupkey                # infa-backup's key (BACKUP_S3_ACCESS_KEY / _SECRET_KEY in Infa's .env, made
#                                          # there when missing), read-only on every bucket
#   .\infa-s3.ps1 show                     # nodes, buckets, keys (no secrets)
#
# On the server through the work machine: $env:DOCKER_CONTEXT = "remote" first. Secrets are never printed (except by
# newkey, which you asked for).
param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet("init", "newkey", "project", "backupkey", "show")][string]$Action,
    [string]$Name,
    [string[]]$Buckets,
    [string]$EnvFile,
    [string]$Capacity = "50G",
    [string]$Zone = "home",
    [string]$Container = "infa-s3"
)
$ErrorActionPreference = "Stop"

function Hex([int]$bytes) {
    $b = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
    return -join ($b | ForEach-Object { $_.ToString("x2") })
}

# garage CLI inside the container, quiet (no INFO lines); throws when it fails
function Garage {
    $ErrorActionPreference = "Continue"   # judged by the exit code: Windows PowerShell 5.1 would stop on stderr text
    $out = docker exec -e RUST_LOG=warn $Container /garage @args 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "garage $($args -join ' ') failed:`n$($out -join "`n")" }
    return $out
}

# $true when the garage command succeeds (used for "does it exist")
function GarageOk {
    $ErrorActionPreference = "Continue"
    docker exec -e RUST_LOG=warn $Container /garage @args 2>&1 | Out-Null
    return $LASTEXITCODE -eq 0
}

# Infa's own .env (the backup key lives there)
$InfaEnv = Join-Path $PSScriptRoot ".env"

# value of $key in $file, or $null
function Find-EnvValue([string]$file, [string]$key) {
    if (-not (Test-Path $file)) { return $null }
    $line = Get-Content $file | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
    if (-not $line) { return $null }
    return $line.Substring($key.Length + 1).Trim().Trim("'").Trim('"')
}

function Set-EnvValue([string]$file, [string]$key, [string]$value) {
    $lines = [System.Collections.Generic.List[string]](Get-Content $file)
    $i = $lines.FindIndex([Predicate[string]] { param($l) $l -match "^$key=" })
    if ($i -ge 0) { $lines[$i] = "$key=$value" } else { $lines.Add("$key=$value") }
    [System.IO.File]::WriteAllText($file, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding $false))
}

# the backup key's id when it exists in Infa's .env and in Garage, else $null
function Get-BackupKeyId {
    $id = Find-EnvValue $InfaEnv "BACKUP_S3_ACCESS_KEY"
    if ($id -and (GarageOk key info $id)) { return $id }
    return $null
}

# global aliases of all buckets
function Get-BucketNames {
    Garage bucket list | ForEach-Object {
        $t = "$_".Trim() -split '\s+'
        if ($t.Count -ge 3 -and $t[0] -match '^[0-9a-f]{16}$') { $t[2] }
    }
}

function Read-EnvValue([string]$file, [string]$key) {
    $line = Get-Content $file | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
    if (-not $line) { throw "$key is missing in $file" }
    return $line.Substring($key.Length + 1).Trim().Trim("'").Trim('"')
}

if ($Action -eq "newkey") {
    "S3_ACCESS_KEY=GK$(Hex 12)"
    "S3_SECRET_KEY=$(Hex 32)"
    return
}

if ((docker ps --format "{{.Names}}") -notcontains $Container) {
    throw "Container $Container is not running here: check DOCKER_CONTEXT (`$env:DOCKER_CONTEXT = 'remote')"
}

switch ($Action) {
    "init" {
        $layout = Garage layout show
        if (($layout -join "`n") -notmatch "No nodes currently have a role") {
            "Layout already set:"; $layout; return
        }
        $node = ((Garage node id -q) -join "").Split("@")[0]
        Garage layout assign -z $Zone -c $Capacity $node | Out-Null
        Garage layout apply --version 1 | Out-Null
        "Node $($node.Substring(0, 16)) has the storage role (zone $Zone, capacity $Capacity)."
    }
    "project" {
        if (-not $Name -or -not $Buckets -or -not $EnvFile) { throw "project needs -Name, -Buckets and -EnvFile" }
        $id = Read-EnvValue $EnvFile "S3_ACCESS_KEY"
        $secret = Read-EnvValue $EnvFile "S3_SECRET_KEY"
        if ($id -notmatch '^GK[0-9a-f]{24}$' -or $secret -notmatch '^[0-9a-f]{64}$') {
            throw "S3_ACCESS_KEY / S3_SECRET_KEY in $EnvFile are not Garage keys (GK + 24 hex / 64 hex): make a pair with .\infa-s3.ps1 newkey"
        }
        if (GarageOk key info $id) {
            "Key $id ($Name) exists."
        } else {
            Garage key import --yes -n $Name $id $secret | Out-Null
            "Key $id ($Name) imported."
        }
        foreach ($bucket in $Buckets) {
            if (GarageOk bucket info $bucket) { "Bucket $bucket exists." }
            else { Garage bucket create $bucket | Out-Null; "Bucket $bucket created." }
            Garage bucket allow --read --write --owner $bucket --key $id | Out-Null
            "  $Name may read and write $bucket."
        }
        $backupId = Get-BackupKeyId
        if ($backupId) {
            foreach ($bucket in $Buckets) { Garage bucket allow --read $bucket --key $backupId | Out-Null }
            "  infa-backup may read them."
        } else {
            "  (no backup key yet: .\infa-s3.ps1 backupkey gives infa-backup read access to every bucket)"
        }
    }
    "backupkey" {
        $id = Find-EnvValue $InfaEnv "BACKUP_S3_ACCESS_KEY"
        $secret = Find-EnvValue $InfaEnv "BACKUP_S3_SECRET_KEY"
        if ($id -notmatch '^GK[0-9a-f]{24}$' -or $secret -notmatch '^[0-9a-f]{64}$') {
            $id = "GK$(Hex 12)"
            $secret = Hex 32
            Set-EnvValue $InfaEnv "BACKUP_S3_ACCESS_KEY" $id
            Set-EnvValue $InfaEnv "BACKUP_S3_SECRET_KEY" $secret
            "New backup key written to $InfaEnv (keep .env in your password manager)."
        }
        if (GarageOk key info $id) {
            "Key $id (infa-backup) exists."
        } else {
            Garage key import --yes -n infa-backup $id $secret | Out-Null
            "Key $id (infa-backup) imported."
        }
        foreach ($bucket in Get-BucketNames) {
            Garage bucket allow --read $bucket --key $id | Out-Null
            "  infa-backup may read $bucket."
        }
    }
    "show" {
        Garage status
        ""; Garage bucket list
        ""; Garage key list
    }
}
