"""Infrastructure monitoring, capacity assessment, alert dispatch, Prometheus export, and 60s sampler loop."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.message import EmailMessage
import logging
import os
from pathlib import Path
import shutil
import smtplib
import ssl
import time
from typing import Any

import httpx

from knn.core.config import settings
from knn.infrastructure.cache.redis_cache import cache
from knn.infrastructure.database.pool import db_transaction, get_pool_metrics

try:
    import psutil  # type: ignore
except ImportError:  # pragma: no cover - optional in minimal host python
    psutil = None

logger = logging.getLogger(__name__)

_PROCESS = psutil.Process() if psutil is not None else None
if psutil is not None:
    try:
        psutil.cpu_percent(interval=None)
        if _PROCESS is not None:
            _PROCESS.cpu_percent(interval=None)
    except Exception:
        pass

_prev_net_sample: tuple[float, int, int] | None = None
_prev_proc_cpu: tuple[int, int] | None = None
_docker_cache: tuple[float, dict[str, Any]] | None = None
_active_alert_keys: set[str] = set()
_last_alert_sent: dict[str, float] = {}
_monitor_task: asyncio.Task | None = None
_monitor_stop_event: asyncio.Event | None = None


def _read_proc_linux_fallbacks() -> tuple[float, float, tuple[int, int] | None]:
    """Read Linux /proc CPU%, API VmRSS MB, and net bytes when psutil is not installed."""
    global _prev_proc_cpu
    cpu_pct = 0.0
    rss_mb = 0.0
    net_pair: tuple[int, int] | None = None

    try:
        stat_line = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
        parts = [int(x) for x in stat_line.split()[1:]]
        idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
        total = sum(parts)
        if _prev_proc_cpu is not None:
            dt = total - _prev_proc_cpu[0]
            di = idle - _prev_proc_cpu[1]
            if dt > 0:
                cpu_pct = round(max(0.0, min(100.0, (1.0 - (di / dt)) * 100.0)), 2)
        _prev_proc_cpu = (total, idle)
    except Exception:
        pass

    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                rss_mb = round(kb / 1024.0, 2)
                break
    except Exception:
        pass

    try:
        rx_total = 0
        tx_total = 0
        for line in Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]:
            if ":" not in line:
                continue
            iface, data = line.split(":", 1)
            if iface.strip() == "lo":
                continue
            cols = data.split()
            if len(cols) >= 9:
                rx_total += int(cols[0])
                tx_total += int(cols[8])
        net_pair = (rx_total, tx_total)
    except Exception:
        pass

    return cpu_pct, rss_mb, net_pair


def _parse_docker_container_stat(info: dict[str, Any], raw_stat: dict[str, Any] | None) -> dict[str, Any]:
    names = info.get("Names") or []
    raw_name = (names[0] if names else info.get("Id", "")[:12]).lstrip("/")
    labels = info.get("Labels") or {}
    service = labels.get("com.docker.compose.service") or raw_name
    state = str(info.get("State") or "unknown").lower()

    cpu_pct = 0.0
    mem_used_mb = 0.0
    mem_limit_mb = 0.0
    mem_pct = 0.0
    net_rx_mb = 0.0
    net_tx_mb = 0.0

    if isinstance(raw_stat, dict) and state == "running":
        cpu_stats = raw_stat.get("cpu_stats") or {}
        precpu_stats = raw_stat.get("precpu_stats") or {}
        cpu_usage = (cpu_stats.get("cpu_usage") or {}).get("total_usage") or 0
        precpu_usage = (precpu_stats.get("cpu_usage") or {}).get("total_usage") or 0
        sys_cpu = cpu_stats.get("system_cpu_usage") or 0
        presys_cpu = precpu_stats.get("system_cpu_usage") or 0
        online_cpus = cpu_stats.get("online_cpus") or len((cpu_stats.get("cpu_usage") or {}).get("percpu_usage") or []) or 1
        cpu_delta = float(cpu_usage - precpu_usage)
        sys_delta = float(sys_cpu - presys_cpu)
        if cpu_delta > 0.0 and sys_delta > 0.0:
            cpu_pct = round((cpu_delta / sys_delta) * float(online_cpus) * 100.0, 2)

        mem_stats = raw_stat.get("memory_stats") or {}
        mem_usage = float(mem_stats.get("usage") or 0)
        mem_details = mem_stats.get("stats") or {}
        # Match Docker CLI formula: subtract inactive_file (cgroup v2) or cache (cgroup v1).
        cache_bytes = float(mem_details.get("inactive_file") or mem_details.get("cache") or 0)
        actual_mem = max(0.0, mem_usage - cache_bytes)
        mem_limit = float(mem_stats.get("limit") or 0)
        mem_used_mb = round(actual_mem / (1024 * 1024), 2)
        mem_limit_mb = round(mem_limit / (1024 * 1024), 2)
        if mem_limit > 0:
            mem_pct = round(min(100.0, (actual_mem / mem_limit) * 100.0), 2)

        networks = raw_stat.get("networks") or {}
        rx_bytes = sum(float((iface or {}).get("rx_bytes") or 0) for iface in networks.values())
        tx_bytes = sum(float((iface or {}).get("tx_bytes") or 0) for iface in networks.values())
        net_rx_mb = round(rx_bytes / (1024 * 1024), 2)
        net_tx_mb = round(tx_bytes / (1024 * 1024), 2)

    return {
        "id": str(info.get("Id") or "")[:12],
        "name": raw_name,
        "service": service,
        "image": str(info.get("Image") or ""),
        "state": state,
        "status": str(info.get("Status") or ""),
        "cpu_pct": cpu_pct,
        "mem_used_mb": mem_used_mb,
        "mem_limit_mb": mem_limit_mb,
        "mem_pct": mem_pct,
        "net_rx_mb": net_rx_mb,
        "net_tx_mb": net_tx_mb,
    }


def collect_docker_containers() -> dict[str, Any]:
    """Read per-container Docker stats via read-only Unix socket or KNN_DOCKER_HOST proxy (10s cached)."""
    global _docker_cache
    now_ts = time.monotonic()
    if _docker_cache is not None and (now_ts - _docker_cache[0]) < 10.0:
        return _docker_cache[1]

    docker_host = os.environ.get("KNN_DOCKER_HOST", "").strip()
    sock_path = os.environ.get("KNN_DOCKER_SOCKET", "/var/run/docker.sock").strip()

    client_kwargs: dict[str, Any] = {"timeout": 3.0}
    if docker_host.startswith("http://") or docker_host.startswith("https://"):
        client_kwargs["base_url"] = docker_host.rstrip("/")
        source = "proxy"
    elif sock_path and Path(sock_path).exists():
        client_kwargs["transport"] = httpx.HTTPTransport(uds=sock_path)
        client_kwargs["base_url"] = "http://docker"
        source = "socket"
    else:
        return {"available": False, "source": "none", "containers": [], "summary": {}}

    try:
        with httpx.Client(**client_kwargs) as client:
            resp = client.get("/containers/json", params={"all": "1"})
            resp.raise_for_status()
            all_containers = resp.json()
            if not isinstance(all_containers, list):
                return {"available": False, "source": source, "containers": [], "summary": {}}

            project_filter = os.environ.get("KNN_DOCKER_PROJECT", "knn-local").strip().lower()
            filtered = [
                c
                for c in all_containers
                if str((c.get("Labels") or {}).get("com.docker.compose.project", "")).lower() == project_filter
                or any(str(n).lstrip("/").lower().startswith("knn-") for n in (c.get("Names") or []))
            ]
            targets = (filtered or all_containers)[:20]

            def _fetch_one(c_info: dict[str, Any]) -> dict[str, Any]:
                if str(c_info.get("State") or "").lower() != "running":
                    return _parse_docker_container_stat(c_info, None)
                cid = c_info.get("Id")
                try:
                    with httpx.Client(**client_kwargs) as sub:
                        sresp = sub.get(f"/containers/{cid}/stats", params={"stream": "false"})
                        sresp.raise_for_status()
                        return _parse_docker_container_stat(c_info, sresp.json())
                except Exception:
                    return _parse_docker_container_stat(c_info, None)

            with ThreadPoolExecutor(max_workers=min(6, max(1, len(targets)))) as pool_exec:
                parsed = list(pool_exec.map(_fetch_one, targets))

        parsed.sort(key=lambda item: (item["state"] != "running", -item["cpu_pct"], item["name"]))
        running = [c for c in parsed if c["state"] == "running"]
        total_cpu = round(sum(c["cpu_pct"] for c in running), 2)
        total_mem_used = round(sum(c["mem_used_mb"] for c in running), 2)
        total_mem_limit = round(sum(c["mem_limit_mb"] for c in running), 2)
        total_mem_pct = round(min(100.0, (total_mem_used / total_mem_limit) * 100.0), 2) if total_mem_limit > 0 else 0.0
        total_rx = round(sum(c["net_rx_mb"] for c in running), 2)
        total_tx = round(sum(c["net_tx_mb"] for c in running), 2)

        result = {
            "available": True,
            "source": source,
            "containers": parsed,
            "summary": {
                "running_count": len(running),
                "total_count": len(parsed),
                "total_cpu_pct": total_cpu,
                "total_mem_used_mb": total_mem_used,
                "total_mem_limit_mb": total_mem_limit,
                "total_mem_pct": total_mem_pct,
                "total_net_rx_mb": total_rx,
                "total_net_tx_mb": total_tx,
            },
        }
        _docker_cache = (now_ts, result)
        return result
    except Exception as exc:
        logger.debug("Docker container stats unavailable: %s", exc)
        return {"available": False, "source": source, "containers": [], "summary": {}}


def _read_cgroup_v2_memory() -> tuple[float, float, float] | None:
    """Read Linux cgroup v2 container memory usage if available (used_mb, total_mb, pct)."""
    cur_path = Path("/sys/fs/cgroup/memory.current")
    max_path = Path("/sys/fs/cgroup/memory.max")
    if not cur_path.exists() or not max_path.exists():
        return None
    try:
        raw_cur = cur_path.read_text(encoding="utf-8").strip()
        raw_max = max_path.read_text(encoding="utf-8").strip()
        if not raw_cur.isdigit() or not raw_max.isdigit():
            return None
        cur_bytes = int(raw_cur)
        max_bytes = int(raw_max)
        if max_bytes <= 0:
            return None
        used_mb = round(cur_bytes / (1024 * 1024), 2)
        total_mb = round(max_bytes / (1024 * 1024), 2)
        pct = round(min(100.0, (cur_bytes / max_bytes) * 100.0), 2)
        return used_mb, total_mb, pct
    except Exception:
        return None


def _collect_host_metrics() -> dict[str, Any]:
    global _prev_net_sample

    cpu_pct = 0.0
    api_cpu_pct = 0.0
    ram_pct = 0.0
    ram_used_mb = 0.0
    ram_total_mb = 0.0
    api_ram_mb = 0.0
    net_in_kbps = 0.0
    net_out_kbps = 0.0
    psutil_available = psutil is not None

    if psutil is not None:
        try:
            cpu_pct = round(float(psutil.cpu_percent(interval=None)), 2)
            if _PROCESS is not None:
                api_cpu_pct = round(float(_PROCESS.cpu_percent(interval=None)), 2)
                api_ram_mb = round(float(_PROCESS.memory_info().rss) / (1024 * 1024), 2)
            vm = psutil.virtual_memory()
            ram_pct = round(float(vm.percent), 2)
            ram_used_mb = round(float(vm.used) / (1024 * 1024), 2)
            ram_total_mb = round(float(vm.total) / (1024 * 1024), 2)

            net = psutil.net_io_counters()
            now_ts = time.monotonic()
            if net is not None:
                if _prev_net_sample is not None:
                    dt = max(0.001, now_ts - _prev_net_sample[0])
                    net_in_kbps = round(max(0.0, (net.bytes_recv - _prev_net_sample[1]) / 1024.0 / dt), 2)
                    net_out_kbps = round(max(0.0, (net.bytes_sent - _prev_net_sample[2]) / 1024.0 / dt), 2)
                _prev_net_sample = (now_ts, int(net.bytes_recv), int(net.bytes_sent))
        except Exception as exc:
            logger.debug("psutil metric collection partial error: %s", exc)
    else:
        proc_cpu, proc_rss, proc_net = _read_proc_linux_fallbacks()
        cpu_pct = proc_cpu
        api_ram_mb = proc_rss
        if proc_net is not None:
            now_ts = time.monotonic()
            if _prev_net_sample is not None:
                dt = max(0.001, now_ts - _prev_net_sample[0])
                net_in_kbps = round(max(0.0, (proc_net[0] - _prev_net_sample[1]) / 1024.0 / dt), 2)
                net_out_kbps = round(max(0.0, (proc_net[1] - _prev_net_sample[2]) / 1024.0 / dt), 2)
            _prev_net_sample = (now_ts, proc_net[0], proc_net[1])

    cgroup_mem = _read_cgroup_v2_memory()
    if cgroup_mem is not None:
        ram_used_mb, ram_total_mb, ram_pct = cgroup_mem

    disk_pct = 0.0
    disk_free_gb = 0.0
    disk_total_gb = 0.0
    try:
        usage = shutil.disk_usage(".")
        if usage.total > 0:
            disk_pct = round((usage.used / usage.total) * 100.0, 2)
            disk_free_gb = round(usage.free / (1024**3), 2)
            disk_total_gb = round(usage.total / (1024**3), 2)
    except Exception:
        pass

    return {
        "cpu_pct": cpu_pct,
        "api_cpu_pct": api_cpu_pct,
        "ram_pct": ram_pct,
        "ram_used_mb": ram_used_mb,
        "ram_total_mb": ram_total_mb,
        "api_ram_mb": api_ram_mb,
        "disk_pct": disk_pct,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "net_in_kbps": net_in_kbps,
        "net_out_kbps": net_out_kbps,
        "vps_cpu_cores": settings.vps_cpu_cores,
        "vps_ram_gb": settings.vps_ram_gb,
        "psutil_available": psutil_available,
    }


def _collect_postgres_metrics(conn=None) -> dict[str, Any]:
    pool_stats = get_pool_metrics()
    pg: dict[str, Any] = {
        "ok": bool(pool_stats.get("initialized")),
        "pool_size": int(pool_stats.get("pool_size") or 0),
        "pool_available": int(pool_stats.get("pool_available") or 0),
        "pool_waiting": int(pool_stats.get("requests_waiting") or 0),
        "active_conns": 0,
        "idle_conns": 0,
        "slow_queries": 0,
        "cache_hit_pct": 0.0,
        "db_size_mb": 0.0,
        "db_max_disk_gb": settings.db_max_disk_gb,
        "db_disk_used_pct": 0.0,
        "db_disk_free_gb": settings.db_max_disk_gb,
    }
    if conn is None:
        return pg

    try:
        stat_row = conn.execute(
            """
            SELECT COALESCE(blks_hit, 0) AS blks_hit,
                   COALESCE(blks_read, 0) AS blks_read,
                   pg_database_size(current_database()) AS db_size_bytes
            FROM pg_stat_database
            WHERE datname = current_database()
            """
        ).fetchone()
        if stat_row is not None:
            hits = float(stat_row["blks_hit"] or 0)
            reads = float(stat_row["blks_read"] or 0)
            pg["cache_hit_pct"] = round((hits / (hits + reads)) * 100.0, 2) if (hits + reads) > 0 else 100.0
            db_size_mb = round(float(stat_row["db_size_bytes"] or 0) / (1024 * 1024), 2)
            pg["db_size_mb"] = db_size_mb
            max_db_mb = max(1.0, settings.db_max_disk_gb * 1024.0)
            pg["db_disk_used_pct"] = round(min(100.0, (db_size_mb / max_db_mb) * 100.0), 2)
            pg["db_disk_free_gb"] = round(max(0.0, settings.db_max_disk_gb - (db_size_mb / 1024.0)), 2)

        act_row = conn.execute(
            """
            SELECT count(*) FILTER (WHERE state = 'active') AS active_conns,
                   count(*) FILTER (WHERE state = 'idle') AS idle_conns,
                   count(*) FILTER (
                       WHERE state = 'active'
                         AND query_start IS NOT NULL
                         AND now() - query_start > interval '1 second'
                   ) AS slow_queries
            FROM pg_stat_activity
            WHERE datname = current_database()
            """
        ).fetchone()
        if act_row is not None:
            pg["active_conns"] = int(act_row["active_conns"] or 0)
            pg["idle_conns"] = int(act_row["idle_conns"] or 0)
            pg["slow_queries"] = int(act_row["slow_queries"] or 0)
        pg["ok"] = True
    except Exception as exc:
        logger.debug("PostgreSQL stats query skipped: %s", exc)
    return pg


def assess_capacity(metrics: dict[str, Any]) -> dict[str, Any]:
    """Compute overall capacity status, headroom percentage, bottlenecks, and Vietnamese recommendation."""
    host = metrics.get("host") or {}
    pg = metrics.get("postgres") or {}
    rds = metrics.get("redis") or {}
    traffic = metrics.get("traffic") or {}
    online = metrics.get("online") or {}

    cpu_pct = float(host.get("cpu_pct") or 0.0)
    ram_pct = float(host.get("ram_pct") or 0.0)
    disk_pct = float(host.get("disk_pct") or 0.0)
    db_disk_pct = float(pg.get("db_disk_used_pct") or 0.0)
    docker_sum = (metrics.get("docker") or {}).get("summary") or {}
    vps_ram_mb = max(512.0, settings.vps_ram_gb * 1024.0)
    vps_cluster_ram_pct = (
        round(min(100.0, (float(docker_sum.get("total_mem_used_mb") or 0.0) / vps_ram_mb) * 100.0), 2)
        if docker_sum
        else 0.0
    )
    vps_cluster_cpu_pct = (
        round(min(100.0, float(docker_sum.get("total_cpu_pct") or 0.0) / float(max(1, settings.vps_cpu_cores))), 2)
        if docker_sum
        else 0.0
    )
    eff_cpu_pct = max(cpu_pct, vps_cluster_cpu_pct)
    eff_ram_pct = max(ram_pct, vps_cluster_ram_pct)
    eff_disk_pct = max(disk_pct, db_disk_pct)
    pool_size = int(pg.get("pool_size") or 0)
    pool_avail = int(pg.get("pool_available") or 0)
    pool_waiting = int(pg.get("pool_waiting") or 0)
    pool_used_pct = ((pool_size - pool_avail) / pool_size * 100.0) if pool_size > 0 else 0.0

    redis_used = float(rds.get("used_memory_mb") or 0.0)
    redis_max = float(rds.get("maxmemory_mb") or 0.0)
    redis_mem_pct = (redis_used / redis_max * 100.0) if redis_max > 0 else 0.0
    error_5xx_pct = float(traffic.get("error_5xx_pct") or 0.0)
    p95_ms = float(traffic.get("p95_ms") or 0.0)
    rps = float(traffic.get("rps") or 0.0)
    online_total = int(online.get("online_total") or 0)

    bottlenecks: list[str] = []
    if eff_cpu_pct >= settings.alert_cpu_pct:
        bottlenecks.append(f"CPU cao ({eff_cpu_pct:.1f}% / {settings.vps_cpu_cores} vCPU)")
    if eff_ram_pct >= settings.alert_ram_pct:
        bottlenecks.append(f"RAM cao ({eff_ram_pct:.1f}% / {settings.vps_ram_gb:.0f} GB)")
    if db_disk_pct >= settings.alert_disk_pct:
        bottlenecks.append(f"Dung lượng DB gần chạm trần {settings.db_max_disk_gb:.0f} GB ({db_disk_pct:.1f}%)")
    elif disk_pct >= settings.alert_disk_pct:
        bottlenecks.append(f"Ổ đĩa máy chủ gần đầy ({disk_pct:.1f}%)")
    if pool_waiting > 0:
        bottlenecks.append(f"PostgreSQL pool đang chờ ({pool_waiting} yêu cầu)")
    if not pg.get("ok", True):
        bottlenecks.append("PostgreSQL mất kết nối")
    if not rds.get("ok", True):
        bottlenecks.append("Redis mất kết nối")
    if error_5xx_pct >= 5.0:
        bottlenecks.append(f"Tỷ lệ lỗi 5xx cao ({error_5xx_pct:.1f}%)")

    max_pressure = max(eff_cpu_pct, eff_ram_pct, eff_disk_pct, pool_used_pct, redis_mem_pct)
    headroom_pct = round(max(0.0, min(100.0, 100.0 - max_pressure)), 1)

    if (
        not pg.get("ok", True)
        or eff_cpu_pct >= 95.0
        or eff_ram_pct >= 95.0
        or eff_disk_pct >= 95.0
        or error_5xx_pct >= 10.0
        or pool_waiting >= 5
    ):
        status = "critical"
        recommendation = (
            f"Hệ thống đang quá tải (dự phòng {headroom_pct}%, {online_total} người online, {rps:.2f} RPS). "
            f"Cần xử lý ngay: {', '.join(bottlenecks) or 'kiểm tra tài nguyên máy chủ'}."
        )
    elif bottlenecks or max_pressure >= 85.0:
        status = "warning"
        recommendation = (
            f"Tài nguyên cận ngưỡng cảnh báo (dự phòng {headroom_pct}%, p95 {p95_ms:.0f}ms). "
            f"Nên tối ưu hoặc nâng cấp: {', '.join(bottlenecks) or 'CPU/RAM/Pool'}."
        )
    elif max_pressure >= 70.0 or p95_ms >= 500.0:
        status = "elevated"
        recommendation = (
            f"Hệ thống ổn định ở tải trung bình (dự phòng {headroom_pct}%, {online_total} người online, "
            f"{rps:.2f} RPS, p95 {p95_ms:.0f}ms). Tiếp tục theo dõi giờ cao điểm."
        )
    else:
        status = "healthy"
        recommendation = (
            f"Hạ tầng dư dả (dự phòng {headroom_pct}%, {online_total} người online, "
            f"{rps:.2f} RPS, p95 {p95_ms:.0f}ms). Sẵn sàng phục vụ thêm lưu lượng."
        )

    return {
        "status": status,
        "headroom_pct": headroom_pct,
        "bottlenecks": bottlenecks,
        "recommendation": recommendation,
    }


def collect_system_metrics(conn=None) -> dict[str, Any]:
    """Collect host, PostgreSQL, Redis, live traffic, presence, and capacity assessment."""
    sampled_at = datetime.now(timezone.utc).isoformat()
    metrics: dict[str, Any] = {
        "sampled_at": sampled_at,
        "host": _collect_host_metrics(),
        "postgres": _collect_postgres_metrics(conn),
        "redis": cache.get_redis_health_metrics(),
        "docker": collect_docker_containers(),
        "traffic": cache.get_live_traffic_metrics(minutes=5),
        "online": cache.get_online_counts(window_seconds=90),
    }
    metrics["capacity"] = assess_capacity(metrics)
    return metrics


def evaluate_alerts(metrics: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate active threshold/health alerts from collected metrics."""
    host = metrics.get("host") or {}
    pg = metrics.get("postgres") or {}
    rds = metrics.get("redis") or {}
    traffic = metrics.get("traffic") or {}

    alerts: list[dict[str, Any]] = []
    cpu_pct = float(host.get("cpu_pct") or 0.0)
    if cpu_pct >= settings.alert_cpu_pct:
        alerts.append(
            {
                "key": "cpu_high",
                "severity": "critical" if cpu_pct >= 95.0 else "warning",
                "title": "CPU vượt ngưỡng",
                "message": f"CPU hiện tại {cpu_pct:.1f}% >= ngưỡng {settings.alert_cpu_pct:.1f}%.",
                "value": cpu_pct,
                "threshold": settings.alert_cpu_pct,
            }
        )

    ram_pct = float(host.get("ram_pct") or 0.0)
    if ram_pct >= settings.alert_ram_pct:
        alerts.append(
            {
                "key": "ram_high",
                "severity": "critical" if ram_pct >= 95.0 else "warning",
                "title": "RAM vượt ngưỡng",
                "message": f"RAM hiện tại {ram_pct:.1f}% >= ngưỡng {settings.alert_ram_pct:.1f}%.",
                "value": ram_pct,
                "threshold": settings.alert_ram_pct,
            }
        )

    disk_pct = float(host.get("disk_pct") or 0.0)
    db_disk_pct = float(pg.get("db_disk_used_pct") or 0.0)
    if db_disk_pct >= settings.alert_disk_pct:
        alerts.append(
            {
                "key": "db_disk_high",
                "severity": "critical" if db_disk_pct >= 95.0 else "warning",
                "title": "Dung lượng DB gần chạm trần",
                "message": (
                    f"Database đã dùng {float(pg.get('db_size_mb') or 0.0):.1f} MB / "
                    f"{settings.db_max_disk_gb:.0f} GB ({db_disk_pct:.1f}% >= {settings.alert_disk_pct:.1f}%)."
                ),
                "value": db_disk_pct,
                "threshold": settings.alert_disk_pct,
            }
        )
    if disk_pct >= settings.alert_disk_pct:
        alerts.append(
            {
                "key": "disk_high",
                "severity": "critical" if disk_pct >= 95.0 else "warning",
                "title": "Dung lượng đĩa vượt ngưỡng",
                "message": f"Ổ đĩa đã dùng {disk_pct:.1f}% >= ngưỡng {settings.alert_disk_pct:.1f}%.",
                "value": disk_pct,
                "threshold": settings.alert_disk_pct,
            }
        )

    pool_waiting = int(pg.get("pool_waiting") or 0)
    if pool_waiting > 0:
        alerts.append(
            {
                "key": "db_pool_waiting",
                "severity": "critical" if pool_waiting >= 5 else "warning",
                "title": "PostgreSQL Pool có hàng đợi",
                "message": f"Có {pool_waiting} kết nối đang chờ PostgreSQL pool.",
                "value": pool_waiting,
                "threshold": 0,
            }
        )

    error_5xx_pct = float(traffic.get("error_5xx_pct") or 0.0)
    if error_5xx_pct > 5.0 and int(traffic.get("error_5xx") or 0) > 0:
        alerts.append(
            {
                "key": "error_5xx_high",
                "severity": "critical" if error_5xx_pct >= 10.0 else "warning",
                "title": "Tỷ lệ lỗi 5xx tăng cao",
                "message": f"Lỗi 5xx chiếm {error_5xx_pct:.1f}% (> 5%) trong 5 phút gần nhất.",
                "value": error_5xx_pct,
                "threshold": 5.0,
            }
        )

    if not pg.get("ok", True):
        alerts.append(
            {
                "key": "postgres_down",
                "severity": "critical",
                "title": "PostgreSQL không sẵn sàng",
                "message": "Không thể kết nối hoặc truy vấn PostgreSQL.",
                "value": 0,
                "threshold": 1,
            }
        )

    if not rds.get("ok", True):
        alerts.append(
            {
                "key": "redis_down",
                "severity": "warning",
                "title": "Redis không sẵn sàng",
                "message": "Không thể kết nối Redis cache/presence.",
                "value": 0,
                "threshold": 1,
            }
        )

    return alerts


def _send_alert_webhook(text: str) -> bool:
    url = (settings.alert_webhook_url or "").strip()
    if not url:
        return False
    try:
        # Payload compatible with Discord ("content"), Slack ("text"), and generic webhooks.
        with httpx.Client(timeout=5.0) as client:
            resp = client.post(url, json={"content": text, "text": text})
            return 200 <= resp.status_code < 300
    except Exception as exc:
        logger.warning("Alert webhook delivery failed: %s", exc)
        return False


def _send_alert_email(subject: str, body: str) -> bool:
    recipient = (settings.alert_email_to or "").strip()
    if not recipient or not settings.smtp_enabled or recipient.lower().endswith(".local"):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.smtp_from or settings.smtp_user
    msg["To"] = recipient
    msg.set_content(body)
    try:
        context = ssl.create_default_context()
        if settings.smtp_port == 465:
            with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=10, context=context) as server:
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
                server.ehlo()
                if settings.smtp_use_tls:
                    server.starttls(context=context)
                    server.ehlo()
                server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("Alert email delivery failed: %s", exc)
        return False


def dispatch_alerts_if_needed(metrics: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
    """Dispatch webhook/email alerts with per-key cooldown and [RESOLVED] recovery notices."""
    current_ts = time.time() if now is None else float(now)
    cooldown = max(0, int(settings.alert_cooldown_seconds))
    alerts = evaluate_alerts(metrics)
    current_keys = {a["key"] for a in alerts}

    dispatched: list[str] = []
    for alert in alerts:
        key = alert["key"]
        last_sent = _last_alert_sent.get(key)
        if last_sent is None or (current_ts - last_sent) >= cooldown:
            text = f"[KNN ALERT · {alert['severity'].upper()}] {alert['title']}: {alert['message']}"
            _send_alert_webhook(text)
            _send_alert_email(f"[Knowledge Orbit] Cảnh báo: {alert['title']}", text)
            _last_alert_sent[key] = current_ts
            dispatched.append(key)

    resolved: list[str] = []
    for prev_key in sorted(_active_alert_keys - current_keys):
        text = f"[RESOLVED] Cảnh báo `{prev_key}` trên Knowledge Orbit đã trở về trạng thái bình thường."
        _send_alert_webhook(text)
        _send_alert_email(f"[Knowledge Orbit] [RESOLVED] {prev_key}", text)
        _last_alert_sent.pop(prev_key, None)
        resolved.append(prev_key)

    _active_alert_keys.clear()
    _active_alert_keys.update(current_keys)
    return {"alerts": alerts, "dispatched": dispatched, "resolved": resolved}


def persist_infra_sample(conn, metrics: dict[str, Any]) -> None:
    """Persist a 1-minute infrastructure snapshot and prune samples older than 7 days."""
    host = metrics.get("host") or {}
    pg = metrics.get("postgres") or {}
    rds = metrics.get("redis") or {}
    traffic = metrics.get("traffic") or {}

    conn.execute(
        """
        INSERT INTO infra_metrics_samples (
            sampled_at, cpu_pct, api_cpu_pct, ram_pct, api_ram_mb, disk_pct,
            net_in_kbps, net_out_kbps, db_pool_size, db_pool_available,
            db_pool_waiting, db_active_conns, db_cache_hit_pct, db_size_mb,
            redis_used_mb, redis_evicted_keys, redis_hit_pct,
            rps, p95_latency_ms, error_5xx_pct
        )
        VALUES (
            now(), %s, %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s
        )
        ON CONFLICT (sampled_at) DO NOTHING
        """,
        (
            float(host.get("cpu_pct") or 0.0),
            float(host.get("api_cpu_pct") or 0.0),
            float(host.get("ram_pct") or 0.0),
            float(host.get("api_ram_mb") or 0.0),
            float(host.get("disk_pct") or 0.0),
            float(host.get("net_in_kbps") or 0.0),
            float(host.get("net_out_kbps") or 0.0),
            int(pg.get("pool_size") or 0),
            int(pg.get("pool_available") or 0),
            int(pg.get("pool_waiting") or 0),
            int(pg.get("active_conns") or 0),
            float(pg.get("cache_hit_pct") or 0.0),
            float(pg.get("db_size_mb") or 0.0),
            float(rds.get("used_memory_mb") or 0.0),
            int(rds.get("evicted_keys") or 0),
            float(rds.get("hit_ratio_pct") or 0.0),
            float(traffic.get("rps") or 0.0),
            float(traffic.get("p95_ms") or 0.0),
            float(traffic.get("error_5xx_pct") or 0.0),
        ),
    )
    conn.execute("DELETE FROM infra_metrics_samples WHERE sampled_at < now() - interval '7 days'")


def rollup_hourly_analytics(conn, metrics: dict[str, Any]) -> None:
    """Upsert current UTC hour analytics summary into analytics_hourly_rollups."""
    online = metrics.get("online") or {}
    traffic = metrics.get("traffic") or {}

    conn.execute(
        """
        INSERT INTO analytics_hourly_rollups (
            bucket_hour, active_users, active_guests, new_users, verified_users,
            total_requests, error_4xx, error_5xx, ai_questions, ai_tokens,
            mcp_calls, repo_views, updated_at
        )
        VALUES (
            date_trunc('hour', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC',
            %s, %s,
            (SELECT count(*) FROM users WHERE created_at >= date_trunc('hour', now())),
            (SELECT count(*) FROM users WHERE email_verified_at >= date_trunc('hour', now())),
            %s, %s, %s,
            (SELECT count(*) FROM ai_messages WHERE role = 'assistant' AND created_at >= date_trunc('hour', now())),
            (SELECT COALESCE(sum(total_tokens), 0) FROM ai_messages WHERE role = 'assistant' AND created_at >= date_trunc('hour', now())),
            (SELECT count(*) FROM audit_logs WHERE action LIKE 'mcp.tool.%%' AND created_at >= date_trunc('hour', now())),
            (SELECT COALESCE(sum(view_count), 0) FROM repositories WHERE visibility = 'public'),
            now()
        )
        ON CONFLICT (bucket_hour) DO UPDATE
        SET active_users = GREATEST(analytics_hourly_rollups.active_users, EXCLUDED.active_users),
            active_guests = GREATEST(analytics_hourly_rollups.active_guests, EXCLUDED.active_guests),
            new_users = EXCLUDED.new_users,
            verified_users = EXCLUDED.verified_users,
            total_requests = GREATEST(analytics_hourly_rollups.total_requests, EXCLUDED.total_requests),
            error_4xx = GREATEST(analytics_hourly_rollups.error_4xx, EXCLUDED.error_4xx),
            error_5xx = GREATEST(analytics_hourly_rollups.error_5xx, EXCLUDED.error_5xx),
            ai_questions = EXCLUDED.ai_questions,
            ai_tokens = EXCLUDED.ai_tokens,
            mcp_calls = EXCLUDED.mcp_calls,
            repo_views = EXCLUDED.repo_views,
            updated_at = now()
        """,
        (
            int(online.get("online_users") or 0),
            int(online.get("online_guests") or 0),
            int(traffic.get("total_requests") or 0),
            int(traffic.get("error_4xx") or 0),
            int(traffic.get("error_5xx") or 0),
        ),
    )


def format_prometheus_metrics(metrics: dict[str, Any]) -> str:
    """Format collected metrics as Prometheus / OpenMetrics text exposition."""
    host = metrics.get("host") or {}
    pg = metrics.get("postgres") or {}
    rds = metrics.get("redis") or {}
    traffic = metrics.get("traffic") or {}
    online = metrics.get("online") or {}
    cap = metrics.get("capacity") or {}

    lines = [
        "# HELP knn_online_users Active authenticated users in the 90s presence window.",
        "# TYPE knn_online_users gauge",
        f"knn_online_users {int(online.get('online_users') or 0)}",
        "# HELP knn_online_guests Active anonymous guests in the 90s presence window.",
        "# TYPE knn_online_guests gauge",
        f"knn_online_guests {int(online.get('online_guests') or 0)}",
        "# HELP knn_http_rps HTTP requests per second (5m window).",
        "# TYPE knn_http_rps gauge",
        f"knn_http_rps {float(traffic.get('rps') or 0.0):.4f}",
        "# HELP knn_http_p95_latency_ms HTTP p95 latency in milliseconds.",
        "# TYPE knn_http_p95_latency_ms gauge",
        f"knn_http_p95_latency_ms {float(traffic.get('p95_ms') or 0.0):.2f}",
        "# HELP knn_http_error_5xx_pct HTTP 5xx error percentage (5m window).",
        "# TYPE knn_http_error_5xx_pct gauge",
        f"knn_http_error_5xx_pct {float(traffic.get('error_5xx_pct') or 0.0):.2f}",
        "# HELP knn_host_cpu_pct Host CPU utilization percentage.",
        "# TYPE knn_host_cpu_pct gauge",
        f"knn_host_cpu_pct {float(host.get('cpu_pct') or 0.0):.2f}",
        "# HELP knn_host_ram_pct Host or container RAM utilization percentage.",
        "# TYPE knn_host_ram_pct gauge",
        f"knn_host_ram_pct {float(host.get('ram_pct') or 0.0):.2f}",
        "# HELP knn_api_ram_mb API process RSS memory in MB.",
        "# TYPE knn_api_ram_mb gauge",
        f"knn_api_ram_mb {float(host.get('api_ram_mb') or 0.0):.2f}",
        "# HELP knn_host_disk_pct Disk utilization percentage.",
        "# TYPE knn_host_disk_pct gauge",
        f"knn_host_disk_pct {float(host.get('disk_pct') or 0.0):.2f}",
        "# HELP knn_db_pool_size PostgreSQL connection pool size.",
        "# TYPE knn_db_pool_size gauge",
        f"knn_db_pool_size {int(pg.get('pool_size') or 0)}",
        "# HELP knn_db_pool_available PostgreSQL available pool connections.",
        "# TYPE knn_db_pool_available gauge",
        f"knn_db_pool_available {int(pg.get('pool_available') or 0)}",
        "# HELP knn_db_pool_waiting Requests waiting for a PostgreSQL connection.",
        "# TYPE knn_db_pool_waiting gauge",
        f"knn_db_pool_waiting {int(pg.get('pool_waiting') or 0)}",
        "# HELP knn_db_cache_hit_pct PostgreSQL buffer cache hit ratio percentage.",
        "# TYPE knn_db_cache_hit_pct gauge",
        f"knn_db_cache_hit_pct {float(pg.get('cache_hit_pct') or 0.0):.2f}",
        "# HELP knn_redis_used_mb Redis used memory in MB.",
        "# TYPE knn_redis_used_mb gauge",
        f"knn_redis_used_mb {float(rds.get('used_memory_mb') or 0.0):.2f}",
        "# HELP knn_redis_hit_pct Redis keyspace hit ratio percentage.",
        "# TYPE knn_redis_hit_pct gauge",
        f"knn_redis_hit_pct {float(rds.get('hit_ratio_pct') or 0.0):.2f}",
        "# HELP knn_capacity_headroom_pct Estimated infrastructure capacity headroom percentage.",
        "# TYPE knn_capacity_headroom_pct gauge",
        f"knn_capacity_headroom_pct {float(cap.get('headroom_pct') or 0.0):.2f}",
    ]
    return "\n".join(lines) + "\n"


def _run_monitoring_tick_sync() -> None:
    try:
        with db_transaction() as conn:
            metrics = collect_system_metrics(conn)
            persist_infra_sample(conn, metrics)
            rollup_hourly_analytics(conn, metrics)
        dispatch_alerts_if_needed(metrics)
    except Exception as exc:
        logger.warning("Monitoring sampler tick skipped: %s", exc)


async def _monitoring_loop(stop_event: asyncio.Event) -> None:
    while not stop_event.is_set():
        await asyncio.to_thread(_run_monitoring_tick_sync)
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=60.0)
        except asyncio.TimeoutError:
            continue


async def start_monitoring_loop() -> None:
    """Start the 60-second background infrastructure sampler loop inside FastAPI lifespan."""
    global _monitor_task, _monitor_stop_event
    if _monitor_task is not None and not _monitor_task.done():
        return
    _monitor_stop_event = asyncio.Event()
    _monitor_task = asyncio.create_task(_monitoring_loop(_monitor_stop_event))


async def stop_monitoring_loop() -> None:
    """Gracefully stop the background monitoring sampler loop."""
    global _monitor_task, _monitor_stop_event
    if _monitor_stop_event is not None:
        _monitor_stop_event.set()
    if _monitor_task is not None:
        _monitor_task.cancel()
        try:
            await _monitor_task
        except asyncio.CancelledError:
            pass
        _monitor_task = None
    _monitor_stop_event = None
