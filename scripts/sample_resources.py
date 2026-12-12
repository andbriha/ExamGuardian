"""Collect Docker resource samples for a manual multi-user exam."""
import argparse
import csv
from datetime import datetime, timezone
import json
import subprocess
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output")
    parser.add_argument("--project", default="examguardian-dev")
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--interval", type=int, default=5)
    args = parser.parse_args()
    if args.seconds < 1 or args.interval < 2:
        parser.error("Use a positive duration and an interval of at least two seconds.")

    def docker(*command):
        return subprocess.check_output(["docker", *command], text=True, timeout=30).splitlines()

    ids = docker("ps", "--quiet", "--filter", "label=com.docker.compose.project=" + args.project)
    if not ids:
        parser.error("No running containers for this Compose project.")
    with open(args.output, "x", encoding="utf-8", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["utc", "container", "cpu_percent", "memory_mib", "pids", "net_io", "block_io"])
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            start = time.monotonic()
            rows = docker("stats", "--no-stream", "--format", "{{json .}}", *ids)
            timestamp = datetime.now(timezone.utc).isoformat()
            for row in rows:
                sample = json.loads(row)
                memory = sample["MemUsage"].split("/")[0].strip()
                units = {"GiB": 1024, "MiB": 1, "KiB": 1/1024, "B": 1/1048576}
                unit = next(u for u in units if memory.endswith(u))
                mib = float(memory[:-len(unit)]) * units[unit]
                writer.writerow([timestamp, sample["Name"], sample["CPUPerc"].rstrip("%"),
                                 round(mib, 3), sample["PIDs"], sample["NetIO"], sample["BlockIO"]])
            output.flush()
            time.sleep(max(0, min(end, start + args.interval) - time.monotonic()))


if __name__ == "__main__":
    main()
