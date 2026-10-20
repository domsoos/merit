import csv
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

run = Path(os.environ["MERIT_NATIVE_ROLL_RUN"])
driver = os.environ["MERIT_NATIVE_ROLL_DRIVER"]
python = os.environ["MERIT_PY"]
worklist = Path(os.environ["MERIT_BENCH_WORKLIST"])
results = Path(os.environ["MERIT_BENCH_RESULTS_ROOT"])
job = os.environ["SLURM_JOB_ID"]

with worklist.open(newline="") as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 1367

sentinel = rows[0]["request_path"]
assert Path(sentinel).is_file()

systems = ("direct", "cosci", "robin", "sakana")
ports = {"a": 26039, "b": 26040}

# Positions already launched by the prior warm experiments.
external = {
    900: ("a", 75),
    901: ("b", 161),
    902: ("a", 275),
    903: ("b", 388),
    920: ("a", 994),
    921: ("b", 1090),
    930: ("a", 766),
    931: ("b", 881),
}

MAX_ACTIVE = 7
MAX_PER_SERVER = 4
MAX_NEW = 16
MIN_SECONDS_TO_START = 105 * 60
next_pos = 950

started = []
active = {}
completed = []
failed = []
admissions_closed = False

def now():
    return datetime.now(timezone.utc).isoformat()

def seconds_left():
    try:
        p = subprocess.run(
            ["squeue", "-h", "-j", job, "-o", "%L"],
            capture_output=True, text=True, timeout=8
        )
        if p.returncode or not p.stdout.strip():
            return None
        s = p.stdout.strip().splitlines()[0]
        if "-" in s:
            days, s = s.split("-", 1)
            day_count = int(days)
        else:
            day_count = 0
        parts = [int(x) for x in s.split(":")]
        if len(parts) == 3:
            hours, minutes, seconds = parts
        elif len(parts) == 2:
            hours, minutes, seconds = 0, *parts
        else:
            return None
        return day_count * 86400 + hours * 3600 + minutes * 60 + seconds
    except Exception:
        return None

def manifest_complete(index):
    path = results / "tasks" / f"{index:05d}" / "native-execution.json"
    try:
        obj = json.loads(path.read_text())
        return bool(obj.get("four_native_complete")) and all(
            obj.get("systems", {}).get(s, {}).get("complete")
            for s in systems
        )
    except (OSError, ValueError):
        return False

def external_active():
    busy = []
    for pos, (server, index) in external.items():
        lock = results / "tasks" / f"{index:05d}" / ".parallel-worker-active.lock"
        if lock.exists() and not manifest_complete(index):
            busy.append((pos, index, server))
    return busy

def server_ok(port):
    try:
        with urlopen(
            f"http://127.0.0.1:{port}/v1/models",
            timeout=4
        ) as r:
            return r.status == 200
    except Exception:
        return False

def write_status(left, ext):
    state = {
        "timestamp": now(),
        "allocation": job,
        "concurrency_target": MAX_ACTIVE,
        "seconds_left": left,
        "admissions_closed": admissions_closed,
        "external_active": ext,
        "rolling_active": [
            {"position": pos, "index": info["index"],
             "server": info["server"], "pid": info["proc"].pid}
            for pos, info in active.items()
        ],
        "rolling_started": started,
        "rolling_completed": completed,
        "rolling_failed": failed
    }
    tmp = run / "status.json.tmp"
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(run / "status.json")
    with (run / "metrics.jsonl").open("a") as f:
        f.write(json.dumps({
            "timestamp": state["timestamp"],
            "seconds_left": left,
            "external_active": len(ext),
            "rolling_active": len(active),
            "rolling_completed": len(completed),
            "rolling_failed": len(failed),
            "total_active": len(ext) + len(active)
        }) + "\n")

def launch(server):
    global next_pos

    while next_pos < len(rows):
        pos = next_pos
        next_pos += 1
        row = rows[pos]
        idx = int(row["index"])
        task = results / "tasks" / f"{idx:05d}"

        if task.exists():
            continue

        if not Path(row["request_path"]).is_file():
            continue

        env = os.environ.copy()
        env["SLURM_ARRAY_TASK_ID"] = str(pos)
        env["MERIT_OPENAI_BASE_URL"] = (
            f"http://127.0.0.1:{ports[server]}/v1"
        )
        env["MERIT_BENCH_SENTINEL_REQUEST"] = sentinel

        task_run = run / "tasks" / str(pos)
        task_run.mkdir(parents=True, exist_ok=True)

        cmd = [
            python, driver,
            "--request", sentinel,
            "--run-dir", str(task_run),
            "--max-parallel", "2"
        ]

        pre = subprocess.run(
            cmd + ["--preflight"],
            env=env, capture_output=True,
            text=True, timeout=50
        )
        (run / "logs" / f"{pos}.preflight").write_text(
            pre.stdout + "\n" + pre.stderr
        )

        if pre.returncode or "PREFLIGHT=PASS" not in pre.stdout:
            print(f"PREFLIGHT_FAILED position={pos}", flush=True)
            continue

        # Atomically reserve the benchmark result directory.
        # The original driver will create its own worker lock.
        try:
            task.mkdir(mode=0o700)
        except FileExistsError:
            continue

        out = (run / "logs" / f"{pos}.out").open("x")
        err = (run / "logs" / f"{pos}.err").open("x")
        try:
            proc = subprocess.Popen(
                cmd, env=env, stdout=out, stderr=err,
                start_new_session=True
            )
        finally:
            out.close()
            err.close()

        info = {
            "index": idx,
            "server": server,
            "proc": proc,
            "started_at": now(),
        }
        active[pos] = info
        started.append({
            "position": pos,
            "index": idx,
            "server": server,
            "started_at": info["started_at"]
        })
        print(
            f"LAUNCHED position={pos} index={idx} "
            f"server={server} pid={proc.pid}",
            flush=True
        )
        return True

    return False

print(
    f"ROLLING_DISPATCHER_STARTED={now()} "
    f"JOB={job} TARGET={MAX_ACTIVE}",
    flush=True
)

while True:
    for pos, info in list(active.items()):
        rc = info["proc"].poll()
        if rc is None:
            continue
        ok = rc == 0 and manifest_complete(info["index"])
        record = {
            "position": pos,
            "index": info["index"],
            "server": info["server"],
            "exit_code": rc,
            "finished_at": now()
        }
        (completed if ok else failed).append(record)
        del active[pos]
        print(
            f"FINISHED position={pos} index={info['index']} "
            f"verified={ok} rc={rc}",
            flush=True
        )

    ext = external_active()
    left = seconds_left()

    if left is not None and left < MIN_SECONDS_TO_START:
        admissions_closed = True

    if (run / "STOP").exists():
        admissions_closed = True

    if not admissions_closed and left is not None:
        while len(ext) + len(active) < MAX_ACTIVE and len(started) < MAX_NEW:
            counts = {
                server: sum(x[2] == server for x in ext)
                + sum(v["server"] == server for v in active.values())
                for server in ports
            }
            choices = sorted(ports, key=lambda s: counts[s])
            choices = [s for s in choices if counts[s] < MAX_PER_SERVER]

            if not choices:
                break

            server = choices[0]
            if not server_ok(ports[server]):
                print(f"SERVER_UNHEALTHY={server}", flush=True)
                break

            if not launch(server):
                admissions_closed = True
                break

    write_status(left, ext)
    print(
        f"HEARTBEAT time={now()} "
        f"left_seconds={left} "
        f"external={len(ext)} own={len(active)} "
        f"completed={len(completed)} failed={len(failed)} "
        f"admissions_closed={admissions_closed}",
        flush=True
    )

    if (admissions_closed or len(started) >= MAX_NEW) and not active:
        print("ROLLING_DISPATCHER_FINISHED", flush=True)
        break

    time.sleep(30)
