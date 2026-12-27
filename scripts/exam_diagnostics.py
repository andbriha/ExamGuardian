"""Read a local ExamGuardian Compose snapshot without copying service keys to the host."""
import argparse
from datetime import datetime, timezone
import json
import subprocess
import sys


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=15,
                                   stderr=subprocess.DEVNULL).strip()


def services(project):
    rows = docker("ps", "--filter", "label=com.docker.compose.project=" + project,
                  "--format", '{{.ID}} {{.Label "com.docker.compose.service"}}')
    result = {}
    for row in rows.splitlines():
        container, _, name = row.partition(" ")
        if name in ("api", "ai_service", "db"):
            if name in result:
                raise ValueError(f"Multiple {name} replicas. Inspect each replica separately.")
            result[name] = container
    return result


# The SDK watcher stores its build outside /app in development.
CORE = """
if [ -f /app/Api.dll ]; then exec dotnet /app/Api.dll --diagnostics; fi
exec dotnet /build/bin/Api/debug/Api.dll --diagnostics
"""
INFERENCE = """
import json, os, pathlib, urllib.request
with urllib.request.urlopen("http://127.0.0.1:8000/health/ready", timeout=5) as response:
    health = json.load(response)
report = {name: health[name] for name in ("ready", "delivery", "capacity", "degraded")}
if "detector_fallback" in health:
    report["detector_fallback"] = health["detector_fallback"]
if os.getenv("RECORDING_REVIEW_PATH"):
    queue = pathlib.Path(os.environ["INFERENCE_IMAGES_PATH"]) / "recording-review"
    report["unfinishedReviews"] = sum(1 for _ in queue.glob("*.pending"))
print(json.dumps(report))
"""


def snapshot(containers):
    report = {"utc": datetime.now(timezone.utc).isoformat(), "resources": {}, "unavailable": []}
    for name in ("api", "ai_service", "db"):
        if name not in containers:
            report["unavailable"].append(name)

    def collect(key, fn):
        try:
            report[key] = fn()
        except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError):
            report["unavailable"].append(key)

    def resources():
        rows = docker("stats", "--no-stream", "--format", "{{json .}}", *containers.values())
        names = {value: key for key, value in containers.items()}
        result = {}
        for line in rows.splitlines():
            item = json.loads(line)
            name = names[item["Container"]]
            result[name] = {"cpu": item["CPUPerc"], "memory": item["MemUsage"], "pids": item["PIDs"]}
        if set(result) != set(containers):
            raise ValueError("Incomplete Docker resource sample")
        return result

    if containers:
        collect("resources", resources)
    if "api" in containers:
        api = containers["api"]
        collect("core", lambda: json.loads(docker("exec", api, "sh", "-ec", CORE)))
        collect("recordingFreeMiB", lambda: int(docker(
            "exec", api, "df", "-Pk", "/app/ExamVideos").splitlines()[-1].split()[-3]) // 1024)
    if "ai_service" in containers:
        collect("inference", lambda: json.loads(docker(
            "exec", containers["ai_service"], "python", "-c", INFERENCE)))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", default="examguardian-production")
    args = parser.parse_args()
    try:
        report = snapshot(services(args.project))
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        sys.exit(f"Cannot inspect Docker project {args.project}: {exc}")
    print(json.dumps(report, indent=2))
    return int(bool(report["unavailable"]))


if __name__ == "__main__":
    sys.exit(main())
