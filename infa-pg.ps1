# Databases on the shared PostgreSQL (infa-postgres). Every step is safe to run again.
#
#   .\infa-pg.ps1 database -Name catalog -EnvFile <project>\.env -PasswordKey DB_PASSWORD_CATALOG -Extensions pg_trgm
#        database "catalog" owned by the login role "catalog" (or -Role), password from the project's .env;
#        only that role may connect to it (other projects' roles can't); extensions created as admin
#   .\infa-pg.ps1 show        # databases with size and owner, login roles (no passwords)
#
# On the server through the work machine: $env:DOCKER_CONTEXT = "remote" first. Passwords go to psql on stdin,
# never on a command line, and are never printed. For new projects prefer prefixed names (e.g. fm_app, bs_catalog).
param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet("database", "show")][string]$Action,
    [string]$Name,
    [string]$Role,
    [string]$EnvFile,
    [string]$PasswordKey,
    [string[]]$Extensions = @(),
    [string]$Container = "infa-postgres"
)
$ErrorActionPreference = "Stop"

# runs SQL (psql script on stdin) as the admin inside the container; throws when it fails
function Psql([string]$sql, [string]$db = "postgres") {
    $ErrorActionPreference = "Continue"   # judged by the exit code: Windows PowerShell 5.1 would stop on stderr text
    $out = $sql | docker exec -i $Container sh -c "tr -d '\r' | psql -U `"`$POSTGRES_USER`" -d $db -v ON_ERROR_STOP=1 -q -X" 2>&1 |
        ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { throw "psql failed:`n$($out -join "`n")" }
    return $out
}

function Read-EnvValue([string]$file, [string]$key) {
    $line = Get-Content $file | Where-Object { $_ -match "^$key=" } | Select-Object -First 1
    if (-not $line) { throw "$key is missing in $file" }
    return $line.Substring($key.Length + 1).Trim().Trim("'").Trim('"')
}

if ((docker ps --format "{{.Names}}") -notcontains $Container) {
    throw "Container $Container is not running here: check DOCKER_CONTEXT (`$env:DOCKER_CONTEXT = 'remote')"
}

switch ($Action) {
    "database" {
        if (-not $Name -or -not $EnvFile -or -not $PasswordKey) { throw "database needs -Name, -EnvFile and -PasswordKey" }
        if (-not $Role) { $Role = $Name }
        foreach ($n in @($Name, $Role) + $Extensions) {
            if ($n -notmatch '^[a-z_][a-z0-9_]*$') { throw "'$n': use lower-case letters, digits and _ only" }
        }
        $password = Read-EnvValue $EnvFile $PasswordKey
        if ($password.Length -lt 12 -or $password -match "['\\]") {
            throw "$PasswordKey in $EnvFile must be at least 12 characters, without ' or \"
        }
        $existed = (Psql "\pset tuples_only on`n\pset format unaligned`nSELECT count(*) FROM pg_database WHERE datname = '$Name';") -join ""
        Psql @"
\set name '$Name'
\set role '$Role'
\set pw '$password'
SELECT format('CREATE ROLE %I LOGIN', :'role') WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role') \gexec
ALTER ROLE :"role" WITH LOGIN PASSWORD :'pw';
SELECT format('CREATE DATABASE %I OWNER %I', :'name', :'role') WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = :'name') \gexec
REVOKE ALL ON DATABASE :"name" FROM PUBLIC;
GRANT ALL ON DATABASE :"name" TO :"role";
"@ | Out-Null
        if ($Extensions.Count -gt 0) {
            Psql (($Extensions | ForEach-Object { "CREATE EXTENSION IF NOT EXISTS `"$_`";" }) -join "`n") $Name | Out-Null
        }
        $what = if ($existed.Trim() -eq "1") { "exists" } else { "created" }
        "Database $Name ($what), owner $Role (password set from $PasswordKey)$(if ($Extensions) { ", extensions: $($Extensions -join ', ')" })."
    }
    "show" {
        Psql @"
SELECT d.datname AS database, pg_get_userbyid(d.datdba) AS owner, pg_size_pretty(pg_database_size(d.datname)) AS size
FROM pg_database d WHERE NOT d.datistemplate ORDER BY 1;
SELECT rolname AS login_role FROM pg_roles WHERE rolcanlogin ORDER BY 1;
"@
    }
}
