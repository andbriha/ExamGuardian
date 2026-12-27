"""Diagnostics for the disposable classroom media replay."""

import json
import os
import subprocess


def log(label, **data):
    print(label, json.dumps(data), flush=True)


def checked(response):
    status, data = response
    if status != 200:
        raise RuntimeError(f"HTTP {status}: {str(data)[:200]}")
    return data


def ai_script(script):
    return json.loads(
        subprocess.check_output(
            ["docker", "exec", os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"], "python", "-c", script],
            timeout=20,
        )
    )


def resources():
    return ai_script("""
import json, pathlib
root=pathlib.Path('/sys/fs/cgroup')
queue=pathlib.Path('/app/images/recording-review')
memory=dict(line.split() for line in (root/'memory.stat').read_text().splitlines())
print(json.dumps(dict(anonMiB=round(int(memory['anon'])/1048576,1),
    fileMiB=round(int(memory['file'])/1048576,1),
    oomKills=int(dict(line.split() for line in (root/'memory.events').read_text().splitlines())['oom_kill']),
    deskPending=len(list(queue.glob('*-desk-*.pending'))),
    totalPending=len(list(queue.glob('*.pending'))))))
""")
