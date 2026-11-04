"""Generates grafana/dashboards/Server/server.json. Edit here, run `python server.py`, commit both."""
import io, json

OUT = __import__('pathlib').Path(__file__).resolve().parent.parent / 'dashboards' / 'Server' / 'server.json'
PROM = {"type": "prometheus", "uid": "prometheus"}
W = 'job="windows"'
panels, pid = [], [0]


def thresholds(*steps):
    return {"mode": "absolute", "steps": [{"color": c, "value": v} for c, v in steps]}


def panel(kind, title, x, y, w, h, targets, unit=None, extra_defaults=None, options=None, desc=None):
    pid[0] += 1
    defaults = {}
    if unit:
        defaults["unit"] = unit
    if extra_defaults:
        defaults.update(extra_defaults)
    p = {"id": pid[0], "type": kind, "title": title, "datasource": PROM,
         "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [dict(t, refId=chr(65 + i), datasource=PROM) for i, t in enumerate(targets)],
         "fieldConfig": {"defaults": defaults, "overrides": []}, "options": options or {}}
    if desc:
        p["description"] = desc
    panels.append(p)


def row(title, y):
    pid[0] += 1
    panels.append({"id": pid[0], "type": "row", "title": title, "collapsed": False,
                   "gridPos": {"x": 0, "y": y, "w": 24, "h": 1}, "panels": []})


stat = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "value", "graphMode": "area"}
# plain numbers (uptime, sizes, watts) are neither good nor bad: without this, Grafana's default thresholds
# (red from 80) paint them red
NEUTRAL = {"color": {"mode": "fixed", "fixedColor": "text"}}
gauge = {"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdMarkers": True}

CPU = f'100 * (1 - avg(rate(windows_cpu_time_total{{{W},mode="idle"}}[5m])))'
RAM_USED = f'windows_memory_physical_total_bytes{{{W}}} - windows_memory_available_bytes{{{W}}}'
RAM_PCT = f'100 * ({RAM_USED}) / windows_memory_physical_total_bytes{{{W}}}'
DISK_FREE_PCT = (f'100 * windows_logical_disk_free_bytes{{{W},volume="C:"}} '
                 f'/ windows_logical_disk_size_bytes{{{W},volume="C:"}}')
# GPUs: nvidia_gpu_exporter (reads nvidia-smi, port 9835, job "nvidia") sees every NVIDIA card, also the P102-100 in
# TCC mode, which Windows' counters and OhmGraphite can't see. Series carry `uuid`; the name is joined from gpu_info.
N = 'job="nvidia"'
GPU_NAME = f' * on (uuid) group_left (name) nvidia_smi_gpu_info{{{N}}}'
VRAM_USED = f'nvidia_smi_memory_used_bytes{{{N}}}'
VRAM_TOTAL = f'nvidia_smi_memory_total_bytes{{{N}}}'
GPU_TEMP = f'nvidia_smi_temperature_gpu{{{N}}}{GPU_NAME}'
GPU_POWER = f'nvidia_smi_power_draw_watts{{{N}}}{GPU_NAME}'
GPU_LOAD = f'100 * nvidia_smi_utilization_gpu_ratio{{{N}}}{GPU_NAME}'
GPU_MEM_PCT = f'100 * {VRAM_USED} / {VRAM_TOTAL}{GPU_NAME}'

# Sensors: OhmGraphite (LibreHardwareMonitor) on the server, port 4445, job "sensors". Labels: hardware, sensor.
# CPU and fan sensors need the PawnIO driver; "Distance to TjMax" readings are excluded from temperatures.
S = 'job="sensors"'
CPU_TEMP = f'max(ohm_cpu_celsius{{{S},sensor!~".*(Distance|TjMax).*"}})'
GPU_HOT = f'{{__name__=~"ohm_gpu(nvidia|amd|intel)_celsius",{S},sensor="GPU Hot Spot"}}'
SSD_TEMP = f'ohm_hdd_celsius{{{S},sensor="Temperature"}}'
temp_gauge = {"min": 20}

row("Now", 0)
panel("gauge", "CPU", 0, 1, 4, 5, [{"expr": CPU, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 70), ("red", 90))},
      options=gauge)
panel("gauge", "RAM used", 4, 1, 4, 5, [{"expr": RAM_PCT, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 80), ("red", 92))},
      options=gauge, desc="Windows + the WSL2 VM of Docker Desktop (both projects)")
panel("gauge", "Disk C: free", 8, 1, 4, 5, [{"expr": DISK_FREE_PCT, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("red", None), ("orange", 20), ("green", 30))},
      options=gauge, desc="Alert below 20 %")
panel("gauge", "GPU memory used", 12, 1, 4, 5,
      [{"expr": GPU_MEM_PCT, "instant": True, "legendFormat": "{{name}}"}],
      unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 80), ("red", 95))},
      options=gauge, desc="One gauge per graphics card (nvidia_gpu_exporter)")
panel("stat", "Uptime", 16, 1, 4, 5, [{"expr": f'time() - windows_system_boot_time_timestamp{{{W}}}', "instant": True}],
      unit="s", extra_defaults=NEUTRAL, options=stat)
panel("stat", "RAM used / total", 20, 1, 4, 5,
      [{"expr": RAM_USED, "instant": True, "legendFormat": "used"},
       {"expr": f'windows_memory_physical_total_bytes{{{W}}}', "instant": True, "legendFormat": "total"}],
      unit="bytes", extra_defaults=NEUTRAL, options={**stat, "graphMode": "none"})

row("Temperatures", 6)
panel("gauge", "CPU", 0, 7, 4, 5, [{"expr": CPU_TEMP, "instant": True}], unit="celsius",
      extra_defaults={**temp_gauge, "max": 100, "thresholds": thresholds(("green", None), ("orange", 75), ("red", 88))},
      options=gauge, desc="Hottest core. Needs the PawnIO driver on the server (README); empty without it")
panel("gauge", "GPU", 4, 7, 4, 5, [{"expr": GPU_TEMP, "instant": True, "legendFormat": "{{name}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 100, "thresholds": thresholds(("green", None), ("orange", 75), ("red", 85))},
      options=gauge, desc="Core temperature, one gauge per graphics card (nvidia_gpu_exporter)")
panel("gauge", "GPU hot spot", 8, 7, 4, 5, [{"expr": GPU_HOT, "instant": True, "legendFormat": "{{hardware}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 110, "thresholds": thresholds(("green", None), ("orange", 85), ("red", 95))},
      options=gauge, desc="The hottest point of the GPU chip, 10-15 °C above the core. Only for cards in WDDM mode "
                          "(OhmGraphite): the P102-100 runs in TCC and has no reading here")
panel("gauge", "SSD", 12, 7, 4, 5, [{"expr": SSD_TEMP, "instant": True, "legendFormat": "{{hardware}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 85, "thresholds": thresholds(("green", None), ("orange", 60), ("red", 70))},
      options=gauge, desc="Samsung 970 PRO warns at 81 °C and slows down above it")
panel("stat", "Power", 16, 7, 8, 5,
      [{"expr": f'ohm_cpu_watts{{{S},sensor="CPU Package"}}', "instant": True, "legendFormat": "CPU"},
       {"expr": GPU_POWER, "instant": True, "legendFormat": "{{name}}"}],
      unit="watt", extra_defaults=NEUTRAL, options={**stat, "graphMode": "none"},
      desc="CPU power needs PawnIO (shows 0 without it)")
panel("timeseries", "Temperatures", 0, 12, 12, 8,
      [{"expr": CPU_TEMP, "legendFormat": "CPU (hottest core)"},
       {"expr": GPU_TEMP, "legendFormat": "{{name}}"},
       {"expr": GPU_HOT, "legendFormat": "{{hardware}} hot spot"},
       {"expr": SSD_TEMP, "legendFormat": "{{hardware}}"}], unit="celsius")
panel("timeseries", "Power", 12, 12, 6, 8,
      [{"expr": f'ohm_cpu_watts{{{S},sensor="CPU Package"}}', "legendFormat": "CPU"},
       {"expr": GPU_POWER, "legendFormat": "{{name}}"}], unit="watt", extra_defaults={"min": 0})
panel("timeseries", "Fans", 18, 12, 6, 8,
      [{"expr": f'{{__name__=~"ohm_.*_rpm",{S}}} > 0', "legendFormat": "{{hardware}} {{sensor}}"}], unit="rotrpm",
      extra_defaults={"min": 0},
      desc="Fans the sensors can see (motherboard needs PawnIO). Empty now: the case fans run on a separate "
           "controller board (2026-10-11); kept for a later setup")

row("History", 20)
panel("timeseries", "CPU %", 0, 21, 12, 8, [{"expr": CPU, "legendFormat": "CPU"}], unit="percent",
      extra_defaults={"min": 0, "max": 100})
panel("timeseries", "Memory", 12, 21, 12, 8,
      [{"expr": RAM_USED, "legendFormat": "used"},
       {"expr": f'windows_memory_committed_bytes{{{W}}}', "legendFormat": "committed"},
       {"expr": f'windows_memory_physical_total_bytes{{{W}}}', "legendFormat": "physical total"}], unit="bytes")
panel("timeseries", "GPU memory", 0, 29, 12, 8,
      [{"expr": VRAM_USED + GPU_NAME, "legendFormat": "{{name}} used"},
       {"expr": VRAM_TOTAL + GPU_NAME, "legendFormat": "{{name}} total"}], unit="bytes",
      desc="Models loaded by Ollama show up here; FashionMark's later too")
panel("timeseries", "GPU load", 12, 29, 12, 8,
      [{"expr": GPU_LOAD, "legendFormat": "{{name}}"}], unit="percent", extra_defaults={"min": 0, "max": 100},
      desc="Share of time the GPU was busy (models, desktop), per card")
panel("timeseries", "Network", 0, 37, 12, 8,
      [{"expr": f'sum(rate(windows_net_bytes_received_total{{{W}}}[5m]))', "legendFormat": "received"},
       {"expr": f'sum(rate(windows_net_bytes_sent_total{{{W}}}[5m]))', "legendFormat": "sent"}], unit="Bps")
panel("timeseries", "Disk free", 12, 37, 12, 8,
      [{"expr": f'windows_logical_disk_free_bytes{{{W},volume=~"[A-Z]:"}}', "legendFormat": "{{volume}}"}],
      unit="bytes")

dash = {"uid": "bs-server", "title": "Server", "tags": ["bikeservice", "host"],
        "description": "The home server itself (windows_exporter; GPUs from nvidia_gpu_exporter; CPU/SSD temperatures "
                       "and fans from OhmGraphite): "
                       "CPU, RAM, disk, GPU, network. "
                       "Provisioned from infra/observability; edit the JSON there.",
        "timezone": "browser", "refresh": "30s", "time": {"from": "now-6h", "to": "now"},
        "schemaVersion": 41, "editable": False, "panels": panels}
io.open(OUT, 'w', encoding='utf-8', newline='\n').write(json.dumps(dash, indent=2, ensure_ascii=False) + '\n')
print('ok', len(panels))
