# Infa observability

The Grafana stack of the home server, for every project (moved here from newBikeService on 2026-11-04; its ADR-0007
still holds the "why"): **Alloy** collects, **Prometheus** (metrics), **Loki** (logs) and **Tempo** (traces) store,
**Grafana** shows. Containers `infa-alloy`, `infa-prometheus`, `infa-loki`, `infa-tempo`, `infa-grafana`.

| Path | What |
|---|---|
| `alloy/config.alloy` | Collector: logs of **every** container (Docker socket) → Loki; OTLP metrics → Prometheus; OTLP traces → Tempo; scrapes containers labelled `infa.metrics.port` and the Windows host exporters |
| `prometheus/prometheus.yml` | Storage only (remote-write receiver); retention by flag, `METRICS_RETENTION` (90d) |
| `loki/loki.yml` | Logs, 30 days |
| `tempo/tempo.yml` | Traces, 7 days (Tempo 2.x; 3.x changed its architecture, upgrade later on purpose) |
| `grafana/provisioning/` | Datasources (log ↔ trace links), dashboard provider (one Grafana folder per subfolder), alert rules (`server.yml`, `bikeservice.yml`) |
| `grafana/generate/*.py` | Generators of the dashboard JSON: edit the Python, run it, commit both; never edit the JSON by hand |
| `grafana/dashboards/Server/server.json` | "Server": the home server itself (CPU, RAM, disk C:, temperatures, power, GPUs, network, uptime) |
| `grafana/dashboards/BikeService/overview.json` | "Overview" of newBikeService: services reporting, Postgres/Kafka up, outbox, DLT, 5xx, request rate, error rate, p95 latency, heap, DB connections, warnings/errors |

## Connecting a project
- **Network:** the containers join `infa` (`networks: [default, infa]`, `infa: { external: true }`).
- **Logs:** nothing to do. Alloy reads stdout of every container; Loki labels `project` (compose project),
  `service` (compose service), `container`, and `level` for ECS JSON lines.
- **Metrics and traces (OTLP):** send to `http://infa-alloy:4318` (HTTP) or `infa-alloy:4317` (gRPC). newBikeService:
  `BS_OTLP_ENDPOINT=http://infa-alloy:4318`.
- **A `/metrics` endpoint (exporters):** give the container labels; Alloy finds it through the Docker socket:
  ```yaml
  labels:
    infa.metrics.port: "9187"      # required, port inside the container
    infa.metrics.job: postgres     # optional, default = compose service name
    infa.metrics.path: /metrics    # optional
  ```
  `instance` = container name. Scraped today: `infa-postgres-exporter`, `infa-s3` (Garage, job `s3`),
  `bs-postgres-exporter`, `bs-kafka-exporter`.
- **Dashboards and alerts:** a subfolder of `grafana/dashboards/` (= a Grafana folder) and a file in
  `grafana/provisioning/alerting/`, then rebuild `infa-grafana`.
- **Grafana in the browser:** `/grafana/` behind the project's reverse proxy (newBikeService's Caddy:
  `https://192.168.1.72:8443/grafana/`, `GRAFANA_ROOT_URL`), and `http://127.0.0.1:3000/grafana/` on the server
  itself for when that proxy is down (`ssh -L 3000:127.0.0.1:3000 technic47@192.168.1.72`).
- **Prometheus API:** `http://192.168.1.72:9090` on the LAN (`PROMETHEUS_BIND`, for the ESP-01 monitor; Windows
  firewall rule "Prometheus (LAN 9090)", LocalSubnet only; no login, read-only use only).

## Facts to know when writing queries
- Micrometer's OTLP export uses milliseconds: `http_server_requests_milliseconds_{count,sum,bucket}` (histograms
  have buckets, so `histogram_quantile` works). Labels: `service`, `env`, `uri`, `status`, `method`, `outcome`.
- Loki labels: `project` (compose project), `service` (compose service name, e.g. `bs-garage`), `container`, `level`. Trace and request ids are
  structured metadata: `{service="bs-garage"} | trace_id="…"`.
- ECS log lines carry `traceId`, `spanId`, `requestId`, `userId`.
- The Claude connector (`bs-mcp`): `bs_mcp_tool_duration_milliseconds_{count,sum,bucket}` with `tool` and `outcome`
  (`ok`, `refused`, `api_error`, `blocked`, `failed`, `too_large`); one log line per call, `mcp tool <name> <outcome>`;
  refused logins log `mcp login refused`. The agent's calls carry `userId` `agent:claude` in the services' logs.

## Host metrics (the Windows server)
`windows_exporter` 0.31.8 runs on the server as a Windows service (installed with winget, port 9182); Alloy scrapes it
at `host.docker.internal:9182` (job `windows`). GPU metrics need its `gpu` collector, which is off by default.
The service reads `C:\Program Files\windows_exporter\config.yaml` (enabled 2026-10-07; write it without a BOM, e.g.
`Set-Content -Encoding ascii`, then `Restart-Service windows_exporter`):
```yaml
collectors:
  enabled: "[defaults],gpu"
``` Names: `windows_cpu_time_total`,
`windows_memory_physical_total_bytes` / `_available_bytes`, `windows_logical_disk_free_bytes{volume="C:"}`,
`windows_gpu_adapter_memory_dedicated_bytes{phys}`, `windows_gpu_engine_time_seconds{engtype}`.

## Temperatures, power, fans (OhmGraphite)
`windows_exporter` has no CPU/GPU temperatures on a desktop board. **OhmGraphite** 0.38.0 (LibreHardwareMonitor as a
Windows service, installed 2026-10-11 in `C:\Program Files\OhmGraphite`) serves them for Prometheus on port 4445;
Alloy scrapes `host.docker.internal:4445` (job `sensors`). Its settings are in **`OhmGraphite.exe.config`**:
```xml
<add key="type" value="prometheus" /> <add key="prometheus_host" value="*" />
<add key="prometheus_port" value="4445" /> <add key="interval" value="15" />
```
Firewall rule "OhmGraphite (Prometheus 4445)": TCP 4445 from `LocalSubnet,172.16.0.0/12` (Docker). CPU temperatures,
CPU power and motherboard fans need the **PawnIO** driver (`winget install namazso.PawnIO`, then
`Restart-Service OhmGraphite`); GPU and SSD sensors work without it. Names: `ohm_cpu_celsius{sensor}`,
`ohm_gpunvidia_celsius{hardware,sensor="GPU Core"|"GPU Hot Spot"}`, `ohm_hdd_celsius{sensor="Temperature"}`,
`ohm_cpu_watts{sensor="CPU Package"}`, `ohm_gpunvidia_watts{sensor="GPU Package"}`, `ohm_*_rpm`.
Check on the server: `curl.exe -s http://localhost:4445/metrics | Select-String celsius`.

## GPUs (nvidia_gpu_exporter)
Windows' GPU counters and OhmGraphite only see cards in **WDDM** mode. The P102-100 (10 GB, added 2026-10-12, a
mining card without outputs) must stay in **TCC** mode: switched to WDDM its driver fails (code 43) and the console
locks up; a clean driver reinstall put it back to TCC. **nvidia_gpu_exporter** 1.15.1 reads `nvidia-smi` and sees
both cards. Installed in `C:\Program Files\nvidia_gpu_exporter`, started at boot by the scheduled task
`nvidia_gpu_exporter` (SYSTEM, restarts after 1 min), port 9835, firewall rule like OhmGraphite's; Alloy job
`nvidia`. Names: `nvidia_smi_gpu_info{uuid,name,index,driver_model_current}`, `nvidia_smi_temperature_gpu`,
`nvidia_smi_memory_used_bytes` / `_total_bytes`, `nvidia_smi_utilization_gpu_ratio`, `nvidia_smi_power_draw_watts`
(join the name with `* on (uuid) group_left (name) nvidia_smi_gpu_info`).
Docker Desktop passes only WDDM cards into containers, so a container can't use the P102-100.

## GPUs inside the VMs (passed through)

The host exporter runs with `--collect.backend=exec`: `nvidia-smi` is spawned per scrape, so a card unbound into
`vfio-pci` simply drops out of the output and the remaining card keeps being scraped — no container restart. A card
that comes **back** needs `docker restart infa-nvidia-gpu-exporter`, because the container's `/dev/nvidia*` set is
fixed at start.

Each running VM exposes its own `nvidia_gpu_exporter.exe` on port 9835. Alloy finds them through
`discovery.file "vms"` → `/etc/alloy/vm-targets.json`, so nothing is baked into the image and a cloned VM needs no
rebuild: the libvirt hook (`/etc/libvirt/hooks/qemu` on the host) rewrites that file when a VM starts or stops.

Hook side, one entry per running VM (written atomically; Alloy re-reads every 15 s):

    printf '[{"targets":["%s:9835"],"labels":{"instance":"%s"}}]\n' "$VM_IP" "$VM_NAME" \
        > /etc/alloy/vm-targets.json.tmp && mv /etc/alloy/vm-targets.json.tmp /etc/alloy/vm-targets.json

Seed the file once on the host, otherwise Docker creates a *directory* at that path and the mount breaks:

    echo '[]' | sudo tee /etc/alloy/vm-targets.json

The compose source is an absolute host path (`${ALLOY_VM_TARGETS:-/etc/alloy/vm-targets.json}`) on purpose: the
stack is deployed over the `remote` Docker context, so a relative `./observability/...` source would be resolved on
the Windows client and never exist on the server.

Dashboard legends use `display_name`: `GPU_0` / `GPU_1` by uuid while the card is on the host (stable when
`nvidia-smi` re-numbers the cards after a VM takes one), and the VM's `instance` name once it is passed through.

## Alerts (Grafana only for now; push delivery later as a contact point)
Folder **Server** (`server.yml`): disk C:, hardware too hot. Folder **BikeService** (`bikeservice.yml`): the rest.
Service down (no metrics 3 min) · service keeps crashing at startup ("Application run failed" ≥ 2× in 15 min, Loki) ·
database unreachable (`min(pg_up)` 0 for 2 min, any postgres-exporter) · error rate > 5 % · outbox oldest > 5 min · events in a DLT · no `BACKUP_OK` in 26 h ·
disk C: free < 20 % (10 min) · hardware too hot (CPU > 90 °C, GPU core > 87 °C, SSD > 75 °C for 5 min).

Measured 2026-10-06 (dev PC, idle, whole newBikeService stack incl. these): ~1.8 GB RAM for 13 containers.
