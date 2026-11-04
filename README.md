# Infa

Shared infrastructure of the home server (Windows 11, Docker Desktop / WSL2): services that several projects use, run
once, in one compose project (`infa`). Projects keep only their own services.

| Service | What | For projects (network `infa`) | On the server itself | Starts |
|---|---|---|---|---|
| `infa-s3` | S3 storage, [Garage](https://garagehq.deuxfleurs.fr/) v2.5.0, single node | `http://infa-s3:3900`, region `garage` | `127.0.0.1:3900` | always |
| `infa-postgres` | PostgreSQL 18.6 + pgvector 0.8.7 | `infa-postgres:5432` | `127.0.0.1:5434` | always |
| `infa-kafka` | Kafka 4.4.0 (KRaft), single node | `infa-kafka:9092` | `127.0.0.1:9094` | profile `kafka` |
| `infa-alloy` | Grafana Alloy 1.20.1: collects logs, metrics, traces | OTLP `http://infa-alloy:4318` | — | always |
| `infa-prometheus` | Prometheus 3.15.0, metrics (90 days) | `http://infa-prometheus:9090` | `192.168.1.72:9090` (LAN, ESP-01) | always |
| `infa-loki` | Loki 3.7.8, logs (30 days) | `http://infa-loki:3100` | — | always |
| `infa-tempo` | Tempo 2.10.8, traces (7 days) | `infa-tempo:4317` | — | always |
| `infa-grafana` | Grafana 13.2.3 | `infa-grafana:3000` (a project's proxy, `/grafana/`) | `127.0.0.1:3000` | always |
| `infa-postgres-exporter` / `infa-kafka-exporter` | metrics of `infa-postgres` / `infa-kafka` | — | — | with their service |
| `infa-backup` | nightly backup of every database and bucket, to the server's disk and the NAS | — | `C:\Infa\backup`, NAS `\\192.168.1.13\Public\ServerBackup` | always |

Deployed on the home server since 2026-11-04. **Who uses it:**

| Project | Postgres (owner role = database) | S3 buckets (key name) | Moved in |
|---|---|---|---|
| newBikeService | `bs_catalog`, `bs_garage`, `bs_media`, `bs_ai` | `bikeservice`, `bikeservice-glossary` (`bikeservice`) | 2026-11-04, its `infra/compose/move-to-infa.ps1` |
| FashionMark | `fashion` (role `fashion_user`) | `fashion-sketches` (`fashionmark`) | 2026-11-04, its `move-to-infa.ps1` (backend 0.4.0) |

Monitoring covers both (and every other container's logs). The old `bs-postgres`, FashionMark's `fashion-db` and
MinIO and their volumes are gone: Infa holds the data, `infa-backup` copies them nightly to the server's disk and
the NAS (section Backup).

- **S3, Garage:** MinIO no longer publishes images or updates. Garage is small (one binary, limited to 512 MB here),
  speaks the S3 API, and newBikeService already ran it in its "own infra" variant (ADR-0003, ADR-0011).
- **Postgres with pgvector:** a superset of the plain `postgres:18` image, so it serves FashionMark's kind of database
  and newBikeService's AI search alike. One server, one database + owner role per service, and a role can connect
  only to its own database.
- **Observability:** the Grafana stack, moved here from newBikeService on 2026-11-04 so every project (and the server
  itself) is watched in one place. Logs of every container are collected without any setup; a project sends OTLP to
  `infa-alloy` and labels its exporters. Details, query names, dashboards, alerts: `observability/README.md`.
- **Kafka:** off until a project publishes events (none does yet, 2026-11-02). Turn it on with
  `COMPOSE_PROFILES=kafka` in `.env`. Topics: `<project>.<context>.<event>.v<N>` (e.g. `bs.catalog.item.v1`), created
  by their owners; auto-create is off.

## Rules
- Every container, volume and image is `infa-*` / `infa/*`; the network is `infa`.
- Projects connect over the Docker network `infa`, never through host ports or each other's networks. Host ports are
  bound to `127.0.0.1` only, for admin tools on the server. Exception: Prometheus on the LAN address
  (`PROMETHEUS_BIND`), read-only API for the ESP-01 monitor.
- Configs are baked into images or set in the compose file (no bind mounts), so the stack deploys through a remote
  Docker context. The one exception: Alloy reads the Docker socket (container logs and discovery).
- Secrets live in `.env` only (git-ignored; `.env.example` lists them). Every project gets its own S3 key and its own
  database roles; the admin logins are for setup and backups.
- Data lives in named volumes `infa-s3-meta`, `infa-s3-data`, `infa-postgres-data`, `infa-kafka-data`,
  `infa-alloy-data`, `infa-prometheus-data`, `infa-loki-data`, `infa-tempo-data`, `infa-grafana-data`. **Never**
  `docker compose down -v`, `docker volume prune` or `docker system prune --volumes` on the server.
- Infa never changes a project's own files or containers; each project's repo plugs itself in (network `infa`, its
  own database role and S3 key in its own `.env`).

## Deploy (from the work machine)
```powershell
cd C:\Users\Techn\Documents\JavaProjects\Infa
$env:DOCKER_CONTEXT = "remote"          # the home server; check with: docker context show
$env:COMPOSE_PARALLEL_LIMIT = "1"       # the server's sshd drops parallel connections
docker compose up -d --build
docker ps --filter "name=infa"          # all (healthy)
```
`.env` must exist first: copy `.env.example` and fill in the empty values. Keep `.env` in your password manager too:
Garage and Kafka need the same secret / cluster id on every start.

## S3
```powershell
.\infa-s3.ps1 init                      # once after the first start: the node gets its storage role (capacity 50G,
                                        # a weight for Garage, not a quota)
.\infa-s3.ps1 newkey                    # a fresh key pair: paste it into the project's .env
                                        # (S3_ACCESS_KEY=GK… / S3_SECRET_KEY=…)
.\infa-s3.ps1 project -Name bikeservice -Buckets bikeservice,bikeservice-glossary `
    -EnvFile ..\BikeServiceStuff\newBikeService\infra\compose\.env
                                        # imports that key and creates the buckets; the key may use only these
.\infa-s3.ps1 show                      # nodes, buckets, keys (no secrets)
```
Garage keys must look like `GK` + 24 hex characters, secrets 64 hex characters: keys from MinIO can't be reused.
S3 clients should use path-style addressing (`http://infa-s3:3900/<bucket>/<key>`).

## Postgres
```powershell
.\infa-pg.ps1 database -Name bs_catalog -EnvFile ..\BikeServiceStuff\newBikeService\infra\compose\.env `
    -PasswordKey DB_PASSWORD_CATALOG -Extensions pg_trgm
                                        # database + owner role (password from the project's .env), extensions;
                                        # -Role <name> when the role is called differently
.\infa-pg.ps1 show                      # databases (size, owner), login roles
```
Names: lower-case letters, digits, `_`. New projects should prefix theirs (`fm_app`, `bs_catalog`), so names never
clash. Moving a database in: `pg_dump -Fc` from the old server, `pg_restore --no-owner --role=<owner>` into the
database created here.

### Postgres version
Stay on **18** and take every **minor** update (18.x): those are bug and security fixes with the same data files,
just a newer image tag. Major versions change the data format: an upgrade means dump + restore (or `pg_upgrade`).
Postgres 19 is at release candidate 1 (2026-11), pgvector has no build for it yet, and 18 is supported until
November 2030, so there is no reason to move now; look again once 19.1 or 19.2 and pgvector for 19 are out.
FashionMark's database came from 18.4 (dump + restore on 2026-11-04) and runs on 18.6 here.

## Observability: the move from newBikeService (done 2026-11-04)
Gap of a few minutes in metrics and logs; the app kept running. History (28 days of metrics, logs, traces, Grafana's
own data) was copied over. The commands, as a record:
```powershell
cd C:\Users\Techn\Documents\JavaProjects\Infa
$env:DOCKER_CONTEXT = "remote"; $env:COMPOSE_PARALLEL_LIMIT = "1"
docker compose build                    # infa/alloy, prometheus, loki, tempo, grafana
.\move-observability.ps1                # stops + removes bs-alloy/-prometheus/-loki/-tempo/-grafana, copies their data
docker compose up -d
docker ps --filter "name=infa"

cd ..\BikeServiceStuff\newBikeService\infra\compose
docker compose build bs-caddy           # Caddy now proxies /grafana/ to infa-grafana
docker compose up -d                    # services join "infa", BS_OTLP_ENDPOINT = infa-alloy
```
Check: Grafana at `https://192.168.1.72:8443/grafana/` (old login, old history); in Prometheus
`count by (job, instance) (up)` lists windows, sensors, nvidia, postgres, s3; the ESP-01 shows values. The old
`bikeservice_bs-*` monitoring volumes were deleted afterwards.
On the first start Alloy reads every container's whole log once; Loki refuses lines older than 7 days ("timestamp too
old" errors for a minute), which is harmless.

## Backup
`infa-backup` runs every night at `BACKUP_AT` (04:00, `TZ`):
1. **Databases:** `pg_dump` of every database in `infa-postgres` (all projects) + the roles without passwords, into
   `BACKUP_DIR\db\<UTC stamp>\` (`<database>.dump`, `globals.sql`, `SHA256SUMS`); the newest `BACKUP_KEEP` (14) runs stay.
2. **Files:** every bucket of `infa-s3` mirrored into `BACKUP_DIR\s3\current\<bucket>\`; a file changed or deleted in
   the bucket goes to `s3\changed\<UTC day>\<bucket>\` first and stays there `S3_CHANGED_KEEP_DAYS` (30).
3. **NAS:** the whole `BACKUP_DIR` mirrored to `\\NAS_HOST\NAS_PATH` (WD My Cloud `\\192.168.1.13\Public\ServerBackup`,
   guest login) by rclone's SMB client, with retries while a sleeping NAS spins up. A NAS that is off only makes the
   run `nas=failed`; the local copy is the one that counts.
4. Last log line `BACKUP_OK … nas=ok|failed|off` or `BACKUP_FAILED step="…"`. Grafana (folder Server): "No successful
   Infa backup in 26 hours" (critical) and "Infa backup not copied to the NAS" (warning).

The `Public` share is open to everyone on the LAN without a login: the dumps hold every project's data. A share of
its own with a user (`NAS_USER`, and a password) is the safer setup when that matters.

Setup once, then deploy (from the work machine):
```powershell
$env:DOCKER_CONTEXT = "remote"; $env:COMPOSE_PARALLEL_LIMIT = "1"
.\infa-s3.ps1 backupkey                  # read-only key on every bucket, written into .env (keep .env safe)
docker compose build infa-backup infa-grafana
docker compose up -d infa-backup infa-grafana
docker exec infa-backup /backup/backup.sh       # a first run now: ends with BACKUP_OK … nas=ok
```
A project that adds a bucket with `infa-s3.ps1 project` gives the backup key read access to it automatically.

### Restore
A database (stop the project's services that use it first), from a run's folder:
```powershell
docker exec infa-backup ls /backups/db                                   # the runs
docker exec infa-backup pg_restore --clean --if-exists --exit-on-error -d bs_catalog /backups/db/<stamp>/bs_catalog.dump
```
Objects keep their owner roles (they exist in `infa-postgres`; recreate a missing one with `infa-pg.ps1 database`).
Files: the backup key can only read, so copy back with the project's key (set in this shell, never on the line):
```powershell
$env:RCLONE_CONFIG_INFA_ACCESS_KEY_ID = "<project key>"; $env:RCLONE_CONFIG_INFA_SECRET_ACCESS_KEY = "<secret>"
docker exec -e RCLONE_CONFIG_INFA_ACCESS_KEY_ID -e RCLONE_CONFIG_INFA_SECRET_ACCESS_KEY infa-backup `
    rclone copy /backups/s3/current/fashion-sketches infa:fashion-sketches
```
(an older version of a file: `/backups/s3/changed/<day>/<bucket>/…`). From the NAS alone (server disk lost): the same
folders are under `\\192.168.1.13\Public\ServerBackup`.

## Kafka
```powershell
docker exec infa-kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
```

## Connecting a project
```yaml
services:
  my-service:
    environment:
      S3_ENDPOINT: http://infa-s3:3900
      S3_REGION: garage
      SPRING_DATASOURCE_URL: jdbc:postgresql://infa-postgres:5432/my_db
      SPRING_KAFKA_BOOTSTRAP_SERVERS: infa-kafka:9092
    networks: [default, infa]
networks:
  infa:
    external: true
```
Start Infa before the projects that use it (`external` networks must exist).

## Tested
**Restore from the NAS alone**, 2026-11-04, on the work machine's Docker Desktop: the first run copied from
`\\192.168.1.13\Public\ServerBackup`; `SHA256SUMS` all OK; a throwaway `pgvector/pgvector:0.8.7-pg18-trixie` got the roles
from `globals.sql` and all 5 dumps (`pg_restore --exit-on-error`, extensions included, original owners): 38 tables
and 5,449 rows, identical table by table to the live server. Files: the same counts and byte totals as the live
buckets (1,726 + 198 + 102), all real JPEG / PNG / PDF / WebP. Container and copies deleted afterwards.

On the home server 2026-11-04: both projects moved in with row counts and files compared, their apps healthy,
newBikeService's backup (`BACKUP_OK`) and FashionMark's sketches work.

Before that, 2026-11-02 on the work machine's Docker Desktop, then removed again:
- all three healthy;
- S3: `init`, `project` (twice), upload / read / list / delete from another container (rclone);
- Postgres: `database` (twice) with pgvector + pg_trgm, a role writes into its own database from another container
  and is refused in another project's database;
- Kafka: topic created, message produced and consumed from another container.

## Next
- Backup: running since 2026-11-04 (`infa-backup`, above); restore tested the same day (Tested). Later: a share of
  its own on the NAS instead of `Public`, and a restore test now and then (e.g. every few months).
- Dashboards for Infa itself (Postgres, Garage: the metrics are collected since 2026-11-04, no panels yet).
- Kafka: stays off until a project publishes events.
