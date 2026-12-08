"""Generates grafana/dashboards/Server/server.json. Edit here, run `python server.py`, commit both.

Linux edition (2026-11-22, the home server moved from Windows to Ubuntu):
node_exporter (job "node"): CPU, RAM, disk, network, uptime + hwmon collector (CPU temps, fans, power).
smartctl_exporter (job "smartctl"): NVMe/SATA health and temperature.
nvidia_gpu_exporter (job "nvidia"): every NVIDIA card — same nvidia_smi_* metric names as on Windows.
"""
import io, json

OUT = __import__('pathlib').Path(__file__).resolve().parent.parent / 'dashboards' / 'Server' / 'server.json'
PROM = {"type": "prometheus", "uid": "prometheus"}
W = 'job="node"'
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
    if kind == "timeseries" and options is None:
        options = {"showPoints": "never"}  # lines only, no value dots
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
NEUTRAL = {"color": {"mode": "fixed", "fixedColor": "text"}}
gauge = {"reduceOptions": {"calcs": ["lastNotNull"]}, "showThresholdMarkers": True}

CPU = f'100 * (1 - avg(rate(node_cpu_seconds_total{{{W},mode="idle"}}[5m])))'
RAM_USED = f'node_memory_MemTotal_bytes{{{W}}} - node_memory_MemAvailable_bytes{{{W}}}'
RAM_PCT = f'100 * ({RAM_USED}) / node_memory_MemTotal_bytes{{{W}}}'
# root filesystem of the host (node_exporter sees it via --path.rootfs); the NAS backup mount is not persisted here
DISK_FREE_PCT = f'100 * node_filesystem_avail_bytes{{{W},mountpoint="/"}} / node_filesystem_size_bytes{{{W},mountpoint="/"}}'
# GPUs: nvidia_gpu_exporter (reads nvidia-smi, port 9835, job "nvidia"). Series carry `uuid`; the name is joined
# from gpu_info. short_gpu() shrinks "NVIDIA GeForce RTX 2080 Ti" to "2080 Ti"; display_name() picks the legend.
N = 'job="nvidia"'
GPU_NAME = f' * on (uuid, instance) group_left (name) nvidia_smi_gpu_info{{{N}}}'

def short_gpu(q):
    return f'label_replace({q}, "name", "$1", "name", ".*RTX ([0-9]+ Ti).*")'

# display_name follows the card, not the slot. While the card sits on the host it is named by uuid, so a VM
# taking the other card (nvidia-smi re-numbers what is left) does not shift the labels; once the card is
# passed through, the VM's instance name wins. Order matters: uuid mapping first, instance override last.
HOST_GPU_NAMES = {"f8c2a01d": "GPU_0", "c32ad3ff": "GPU_1"}   # 03:00.0 -> win-player1, 04:00.0 -> win-player2
# The capture group is mandatory: with a bare "win-player.*" the replacement "$1" expands to an empty
# string and Prometheus DELETES display_name instead of renaming it.
VM_INSTANCE = "(win-player.*)"

def display_name(q):
    for uid, label in HOST_GPU_NAMES.items():
        q = f'label_replace({q}, "display_name", "{label}", "uuid", ".*{uid}.*")'
    return f'label_replace({q}, "display_name", "$1", "instance", "{VM_INSTANCE}")'

VRAM_USED = f'nvidia_smi_memory_used_bytes{{{N}}}'
VRAM_TOTAL = f'nvidia_smi_memory_total_bytes{{{N}}}'
VRAM_USED_N = display_name(short_gpu(VRAM_USED + GPU_NAME))
VRAM_TOTAL_N = display_name(short_gpu(VRAM_TOTAL + GPU_NAME))
GPU_TEMP = display_name(short_gpu(f'nvidia_smi_temperature_gpu{{{N}}}{GPU_NAME}'))
GPU_POWER = display_name(short_gpu(f'nvidia_smi_power_draw_watts{{{N}}}{GPU_NAME}'))
GPU_LOAD = display_name(short_gpu(f'100 * nvidia_smi_utilization_gpu_ratio{{{N}}}{GPU_NAME}'))
GPU_MEM_PCT = display_name(short_gpu(f'round(100 * {VRAM_USED} / {VRAM_TOTAL}{GPU_NAME}, 0.1)'))

# Sensors: node_exporter's hwmon collector reads /sys/class/hwmon on the host. Needs the kernel modules:
# coretemp (CPU temperatures, on Xeon via ISA) and nct6775 (motherboard fans). Power channels come from the chips
# that expose them (often none — the panel is then GPU power only, like before).
H = f'{{{W},chip=~".*coretemp.*"}}'
HN = f'{{{W},chip=~"nct6775.*"}}'
CPU_TEMP = f'max(node_hwmon_temp_celsius{H})'
FANS = f'node_hwmon_fan_rpm{HN} > 0'
CPU_POWER = f'node_hwmon_power_average_watts{H}'
temp_gauge = {"min": 20}

# Disk temperature: smartctl_exporter (job "smartctl"). The metric also carries limit pseudo-readings
# (critical_limit_max, maximum_limit_max) — keep only the current temperature.
SM = 'job="smartctl"'
SSD_TEMP = f'smartctl_device_temperature{{{SM},temperature_type="current"}}'

row("Now", 0)
panel("gauge", "CPU", 0, 1, 4, 5, [{"expr": CPU, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 70), ("red", 90))},
      options=gauge)
panel("gauge", "RAM used", 4, 1, 4, 5, [{"expr": RAM_PCT, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 80), ("red", 92))},
      options=gauge, desc="Host RAM; Docker containers included")
panel("gauge", "Disk / free", 8, 1, 4, 5, [{"expr": DISK_FREE_PCT, "instant": True}], unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("red", None), ("orange", 20), ("green", 30))},
      options=gauge, desc="Root filesystem (NVMe). Alert below 20 %")
panel("gauge", "GPU memory used", 12, 1, 4, 5,
      [{"expr": GPU_MEM_PCT, "instant": True, "legendFormat": "{{display_name}}"}],
      unit="percent",
      extra_defaults={"min": 0, "max": 100, "thresholds": thresholds(("green", None), ("orange", 80), ("red", 95))},
      options=gauge, desc="One gauge per graphics card (nvidia_gpu_exporter)")
panel("stat", "Uptime", 16, 1, 4, 5, [{"expr": f'time() - node_boot_time_seconds{{{W}}}', "instant": True}],
      unit="s", extra_defaults=NEUTRAL, options=stat)
panel("stat", "RAM used / total", 20, 1, 4, 5,
      [{"expr": RAM_USED, "instant": True, "legendFormat": "used"},
       {"expr": f'node_memory_MemTotal_bytes{{{W}}}', "instant": True, "legendFormat": "total"}],
      unit="bytes", extra_defaults=NEUTRAL, options={**stat, "graphMode": "none"})

row("Temperatures", 6)
panel("gauge", "CPU", 0, 7, 4, 5, [{"expr": CPU_TEMP, "instant": True}], unit="celsius",
      extra_defaults={**temp_gauge, "max": 100, "thresholds": thresholds(("green", None), ("orange", 75), ("red", 88))},
      options=gauge, desc="Hottest core (coretemp via node_exporter hwmon). Empty if the module is not loaded")
panel("gauge", "GPU", 4, 7, 4, 5, [{"expr": GPU_TEMP, "instant": True, "legendFormat": "{{display_name}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 100, "thresholds": thresholds(("green", None), ("orange", 75), ("red", 85))},
      options=gauge, desc="Core temperature, one gauge per graphics card (nvidia_gpu_exporter)")
panel("gauge", "NVMe", 8, 7, 4, 5, [{"expr": SSD_TEMP, "instant": True, "legendFormat": "{{device}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 85, "thresholds": thresholds(("green", None), ("orange", 60), ("red", 70))},
      options=gauge, desc="Disk temperature from smartctl_exporter (NVMe/SATA)")
panel("gauge", "GPU hot spot", 12, 7, 4, 5, [{"expr": GPU_TEMP, "instant": True, "legendFormat": "{{display_name}}"}],
      unit="celsius",
      extra_defaults={**temp_gauge, "max": 100, "thresholds": thresholds(("green", None), ("orange", 80), ("red", 90))},
      options=gauge, desc="nvidia-smi exposes only the core temperature; this duplicates the GPU panel. "
                          "Hot spot is not available on Linux")
panel("stat", "Power", 16, 7, 8, 5,
      [{"expr": CPU_POWER, "instant": True, "legendFormat": "CPU"},
       {"expr": GPU_POWER, "instant": True, "legendFormat": "{{display_name}}"}],
      unit="watt", extra_defaults=NEUTRAL, options={**stat, "graphMode": "none"},
      desc="CPU package power from hwmon (if the chip exposes it; often empty on server boards) + GPU power draw")
panel("timeseries", "Temperatures", 0, 12, 12, 8,
      [{"expr": CPU_TEMP, "legendFormat": "CPU (hottest core)"},
       {"expr": GPU_TEMP, "legendFormat": "{{display_name}}"},
       {"expr": SSD_TEMP, "legendFormat": "{{device}}"}], unit="celsius")
panel("timeseries", "Power", 12, 12, 6, 8,
      [{"expr": CPU_POWER, "legendFormat": "CPU"},
       {"expr": GPU_POWER, "legendFormat": "{{display_name}}"}], unit="watt", extra_defaults={"min": 0})
panel("timeseries", "Fans", 18, 12, 6, 8,
      [{"expr": FANS, "legendFormat": "{{chip}} {{sensor}}"}], unit="rotrpm",
      extra_defaults={"min": 0},
      desc="Motherboard fans via nct6775 (node_exporter hwmon). Empty until the module is loaded: "
           "sudo modprobe nct6775 (persist in /etc/modules)")

row("History", 20)
panel("timeseries", "CPU %", 0, 21, 12, 8, [{"expr": CPU, "legendFormat": "CPU"}], unit="percent",
      extra_defaults={"min": 0, "max": 100})
panel("timeseries", "Memory", 12, 21, 12, 8,
      [{"expr": RAM_USED, "legendFormat": "used"},
       {"expr": f'node_memory_Committed_AS_bytes{{{W}}}', "legendFormat": "committed"},
       {"expr": f'node_memory_MemTotal_bytes{{{W}}}', "legendFormat": "total"}],
      unit="bytes", desc="committed = all memory apps have asked for (Linux overcommit accounting)")
panel("timeseries", "GPU memory", 0, 29, 12, 8,
      [{"expr": VRAM_USED_N, "legendFormat": "{{display_name}} used"},
       {"expr": VRAM_TOTAL_N, "legendFormat": "{{display_name}} total"}], unit="bytes",
      desc="Models loaded by Ollama show up here; FashionMark's later too")
panel("timeseries", "GPU load", 12, 29, 12, 8,
      [{"expr": GPU_LOAD, "legendFormat": "{{display_name}}"}], unit="percent", extra_defaults={"min": 0, "max": 100},
      desc="Share of time the GPU was busy (models, games), per card")
# Inverted device filter (the ESP monitor's queries use the same idea): picks up the host NIC whatever it is
# called (enp*/eth*/eno*/ens*) and nothing else - excludes loopback, every bridge (br0 sits in front of the
# physical NIC here and would double-count, docker br-*/docker0, libvirt virbr0) and VM taps (veth*/vnet*:
# VM traffic also crosses the physical NIC).
NET_DEV = 'device!~"lo|docker.*|veth.*|vnet.*|virbr.*|br.*"'
panel("timeseries", "Network", 0, 37, 12, 8,
      [{"expr": f'sum(rate(node_network_receive_bytes_total{{{W},{NET_DEV}}}[5m]))', "legendFormat": "received"},
       {"expr": f'sum(rate(node_network_transmit_bytes_total{{{W},{NET_DEV}}}[5m]))', "legendFormat": "sent"}],
      unit="Bps")
panel("timeseries", "Disk free", 12, 37, 12, 8,
      [{"expr": f'node_filesystem_avail_bytes{{{W},mountpoint="/"}}', "legendFormat": "{{mountpoint}}"}],
      unit="bytes")

dash = {"uid": "bs-server", "title": "Server", "tags": ["bikeservice", "host"],
        "description": "The home server itself (Ubuntu: node_exporter + hwmon; disks from smartctl_exporter; "
                       "GPUs from nvidia_gpu_exporter): "
                       "CPU, RAM, disk, GPU, network. "
                       "Provisioned from infra/observability; edit the JSON there.",
        "timezone": "browser", "refresh": "30s", "time": {"from": "now-6h", "to": "now"},
        "schemaVersion": 41, "editable": False, "panels": panels}
io.open(OUT, 'w', encoding='utf-8', newline='\n').write(json.dumps(dash, indent=2, ensure_ascii=False) + '\n')
print('ok', len(panels))
