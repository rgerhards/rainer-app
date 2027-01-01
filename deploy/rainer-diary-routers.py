"""Host-side resource samples for the temporary routing comparison timer."""
import json
from pathlib import Path
import subprocess


def counters(path):
    return {line.split()[0].rstrip(":"): int(line.split()[1])
            for line in Path(path).read_text().splitlines() if len(line.split()) >= 2}


def snapshot():
    memory = counters("/proc/meminfo")
    vm = counters("/proc/vmstat")
    values = {
        "available_mib": memory["MemAvailable"] // 1024,
        "swap_mib": (memory["SwapTotal"] - memory["SwapFree"]) // 1024,
        "reserve_kib": sum(int(line.split()[3]) for line in Path("/proc/swaps").read_text().splitlines()
                           if line.startswith("/swap-reserve.img ")),
        "pswpin": vm["pswpin"], "pswpout": vm["pswpout"],
        "pressure": Path("/proc/pressure/memory").read_text().splitlines()[-1].split()[2],
    }
    for key, name in (("osrm", "rainerapp-routing-1"), ("valhalla", "valhalla-west-valhalla-1"),
                      ("app", "rainerapp-app-1")):
        cid = subprocess.check_output(["docker", "inspect", "-f", "{{.Id}}", name], text=True).strip()
        group = Path("/sys/fs/cgroup/system.slice") / f"docker-{cid}.scope"
        values[key] = {
            field: int((group / ("memory." + field)).read_text()) // 1048576
            for field in ("current", "peak", "swap.current", "swap.peak")
        }
        values[key]["oom_kill"] = counters(group / "memory.events")["oom_kill"]
    return values


def log_sample(phase):
    try:
        print(phase, json.dumps(snapshot(), separators=(",", ":")), flush=True)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        print(phase, "metrics unavailable", type(error).__name__, flush=True)


if __name__ == "__main__":
    log_sample("before")
    try:
        subprocess.run(["docker", "compose", "exec", "-T", "app", "python", "manage.py",
                        "prepare_diary_routers"], check=True)
    finally:
        log_sample("after")
