"""Generates grafana/dashboards/BikeService/overview.json. Edit here, run `python overview.py`, commit both."""
import io, json, os

OUT = __import__('pathlib').Path(__file__).resolve().parent.parent / 'dashboards' / 'BikeService' / 'overview.json'
PROM = {"type": "prometheus", "uid": "prometheus"}
LOKI = {"type": "loki", "uid": "loki"}
NOT_HEALTH = 'uri!~"/actuator.*"'

panels = []
pid = [0]


def panel(kind, title, x, y, w, h, targets, unit=None, ds=PROM, extra=None, desc=None):
    pid[0] += 1
    p = {
        "id": pid[0], "type": kind, "title": title, "datasource": ds,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [dict(t, refId=chr(65 + i), datasource=ds) for i, t in enumerate(targets)],
        "fieldConfig": {"defaults": {}, "overrides": []},
        "options": {},
    }
    if unit:
        p["fieldConfig"]["defaults"]["unit"] = unit
    if desc:
        p["description"] = desc
    if extra:
        for k, v in extra.items():
            p[k] = v
    panels.append(p)


stat_opts = {"options": {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background", "graphMode": "none"}}

panel("stat", "Services reporting", 0, 0, 4, 4,
      [{"expr": 'count(count by (service) (jvm_memory_used_bytes{area="heap"}))', "instant": True}],
      extra=stat_opts, desc="Java services that sent metrics in the last minutes (gateway, garage-service, ...)")
panel("stat", "Postgres up", 4, 0, 4, 4, [{"expr": "min(pg_up{job=\"postgres\"})", "instant": True}],
      extra={**stat_opts, "fieldConfig": {"defaults": {"mappings": [
          {"type": "value", "options": {"0": {"text": "DOWN", "color": "red"}, "1": {"text": "UP", "color": "green"}}}]},
          "overrides": []}})
panel("stat", "Kafka brokers", 8, 0, 4, 4, [{"expr": "max(kafka_brokers)", "instant": True}], extra=stat_opts)
panel("stat", "Outbox: oldest unsent", 12, 0, 4, 4,
      [{"expr": "max(bs_outbox_oldest_age_seconds) or vector(0)", "instant": True}], unit="s",
      extra={**stat_opts, "fieldConfig": {"defaults": {"unit": "s", "thresholds": {"mode": "absolute", "steps": [
          {"color": "green", "value": None}, {"color": "orange", "value": 60}, {"color": "red", "value": 300}]}},
          "overrides": []}},
      desc="Age of the oldest event not yet sent to Kafka; alert above 5 minutes")
panel("stat", "Events in dead-letter topics (24 h)", 16, 0, 4, 4,
      [{"expr": "sum(increase(bs_events_dlt_total[24h])) or vector(0)", "instant": True}],
      extra={**stat_opts, "fieldConfig": {"defaults": {"thresholds": {"mode": "absolute", "steps": [
          {"color": "green", "value": None}, {"color": "red", "value": 1}]}}, "overrides": []}})
panel("stat", "5xx (1 h)", 20, 0, 4, 4,
      [{"expr": f'sum(increase(http_server_requests_milliseconds_count{{status=~"5..",{NOT_HEALTH}}}[1h])) or vector(0)',
        "instant": True}],
      extra={**stat_opts, "fieldConfig": {"defaults": {"thresholds": {"mode": "absolute", "steps": [
          {"color": "green", "value": None}, {"color": "red", "value": 1}]}}, "overrides": []}})

panel("timeseries", "Requests per second", 0, 4, 12, 8,
      [{"expr": f'sum by (service) (rate(http_server_requests_milliseconds_count{{{NOT_HEALTH}}}[5m]))',
        "legendFormat": "{{service}}"}], unit="reqps")
panel("timeseries", "Error rate (5xx)", 12, 4, 12, 8,
      [{"expr": f'100 * sum by (service) (rate(http_server_requests_milliseconds_count{{status=~"5..",{NOT_HEALTH}}}[5m]))'
                f' / sum by (service) (rate(http_server_requests_milliseconds_count{{{NOT_HEALTH}}}[5m]))',
        "legendFormat": "{{service}}"}], unit="percent")
panel("timeseries", "Latency p95", 0, 12, 12, 8,
      [{"expr": f'histogram_quantile(0.95, sum by (service, le) (rate(http_server_requests_milliseconds_bucket{{{NOT_HEALTH}}}[5m])))',
        "legendFormat": "{{service}}"}], unit="ms")
panel("timeseries", "Slowest endpoints (p95)", 12, 12, 12, 8,
      [{"expr": f'topk(5, histogram_quantile(0.95, sum by (service, uri, le) (rate(http_server_requests_milliseconds_bucket{{{NOT_HEALTH}}}[15m]))))',
        "legendFormat": "{{service}} {{uri}}"}], unit="ms")
panel("timeseries", "JVM heap used", 0, 20, 12, 8,
      [{"expr": 'sum by (service) (jvm_memory_used_bytes{area="heap"})', "legendFormat": "{{service}}"}],
      unit="bytes")
panel("timeseries", "DB connections in use", 12, 20, 12, 8,
      [{"expr": "sum by (service) (hikaricp_connections_active)", "legendFormat": "{{service}}"}])
panel("logs", "Warnings and errors (bikeservice services)", 0, 28, 24, 10,
      [{"expr": '{service=~"bs-.+", level=~"WARN|ERROR"}'}], ds=LOKI,
      extra={"options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending",
                         "enableLogDetails": True}})

dashboard = {
    "uid": "bs-overview",
    "title": "Overview",
    "description": "BikeService health at a glance (ADR-0007). Provisioned from infra/observability; edit the JSON there.",
    "tags": ["bikeservice"],
    "timezone": "browser",
    "refresh": "30s",
    "time": {"from": "now-6h", "to": "now"},
    "schemaVersion": 41,
    "editable": False,
    "panels": panels,
}
io.open(OUT, 'w', encoding='utf-8', newline='\n').write(json.dumps(dashboard, indent=2, ensure_ascii=False) + '\n')
print('ok', len(panels))
