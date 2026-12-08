#!/usr/bin/env python3
"""Run the KT-3 smoke cases against an explicitly selected test YT cluster.

The NBD devices must be provisioned beforehand. This script never formats them.
"""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time
import uuid


SIZE = 1073741824
BLOCK_SIZE = 4096
TASK_ONE = "nbd_course_demo"
TASK_TWO = "nbd_course_two"


def nbd_volume(table):
    return {
        "disk_space": SIZE,
        "nbd_disk": {"dynamic_table": {
            "table_path": table,
            "block_size": BLOCK_SIZE,
            "max_cached_block_count": 1024,
            "read_batch_size": 16,
            "write_batch_size": 16,
        }},
    }


def make_spec(task_name, volumes, mounts, command, tag_filter, restrict_porto_place):
    task = {
        "job_count": 1,
        "command": command,
        "disk_request": {"disk_space": SIZE},
        "nbd_volumes": volumes,
        "nbd_mounts": [{"volume_id": key, "mount_path": path} for key, path in mounts],
    }
    if restrict_porto_place:
        task["restrict_porto_place"] = True
    spec = {
        "max_failed_job_count": 1,
        "enable_root_volume_disk_quota": False,
        "tasks": {task_name: task},
    }
    if tag_filter:
        spec["scheduling_tag_filter"] = tag_filter
    return spec


def single_spec(table, token, verify, tag_filter, restrict_porto_place):
    path = "/slot/sandbox/work"
    marker = path + "/kt3-marker.txt"
    quoted = shlex.quote(token)
    commands = [
        "set -eu",
        f"test \"$(findmnt -n -o FSTYPE -T {path})\" = ext4",
        f"findmnt -n -o SOURCE -T {path} | grep -E '^/dev/nbd[0-9]+$' >&2",
    ]
    if verify:
        commands += [f"grep -Fx -- {quoted} {marker} >/dev/null", "echo KT3_AT002_OLD_MARKER_FOUND >&2"]
    else:
        commands += [f"printf '%s\\n' {quoted} >> {marker}", "sync", "echo KT3_AT001_MARKER_WRITTEN >&2"]
    return make_spec(
        TASK_ONE, {"work": nbd_volume(table)}, [("work", path)],
        "; ".join(commands), tag_filter, restrict_porto_place,
    )


def two_spec(table, token, verify, tag_filter, restrict_porto_place):
    a, b = "/slot/sandbox/notebooks", "/slot/sandbox/datasets"
    qa, qb = shlex.quote(token + "-notebooks"), shlex.quote(token + "-datasets")
    commands = [
        "set -eu",
        f"test \"$(findmnt -n -o FSTYPE -T {a})\" = ext4",
        f"test \"$(findmnt -n -o FSTYPE -T {b})\" = ext4",
        f"test \"$(findmnt -n -o SOURCE -T {a})\" != \"$(findmnt -n -o SOURCE -T {b})\"",
        f"test \"$(stat -c %d {a})\" != \"$(stat -c %d {b})\"",
    ]
    if verify:
        commands += [
            f"grep -Fx -- {qa} {a}/kt3-marker.txt >/dev/null",
            f"grep -Fx -- {qb} {b}/kt3-marker.txt >/dev/null",
            "echo KT3_AT005_BOTH_OLD_MARKERS_FOUND >&2",
        ]
    else:
        commands += [
            f"printf '%s\\n' {qa} >> {a}/kt3-marker.txt",
            f"printf '%s\\n' {qb} >> {b}/kt3-marker.txt",
            "sync", "echo KT3_AT004_TWO_VOLUMES_WRITTEN >&2",
        ]
    return make_spec(
        TASK_TWO, {"notebooks": nbd_volume(table), "datasets": nbd_volume(table)},
        [("notebooks", a), ("datasets", b)],
        "; ".join(commands), tag_filter, restrict_porto_place,
    )


def invalid_spec(table, tag_filter, restrict_porto_place):
    return make_spec(
        "nbd_course_invalid", {"work": nbd_volume(table)},
        [("work", "/tmp/work")], "true", tag_filter, restrict_porto_place,
    )


def collect_jobs(yt, operation_id):
    deadline = time.monotonic() + 30
    while True:
        jobs = yt.list_jobs(operation_id, with_stderr=True)["jobs"]
        if jobs or time.monotonic() >= deadline:
            return jobs
        time.sleep(1)


def run_positive(yt, spec, expected):
    op = yt.run_operation(yt.VanillaSpecBuilder().spec(spec), sync=False)
    op.wait(check_result=False, print_progress=False, timeout=600_000)
    state = str(op.get_state())
    jobs = collect_jobs(yt, op.id)
    details = {"operation_id": op.id, "state": state, "jobs": []}
    for job in jobs:
        stderr = yt.get_job_stderr(op.id, job["id"]).read().decode("utf-8", "replace")
        details["jobs"].append({"id": job["id"], "state": job.get("state"), "stderr": stderr})
    details["passed"] = state == "completed" and len(jobs) == 1 and expected in details["jobs"][0]["stderr"]
    return details


def run_negative(yt, spec):
    try:
        op = yt.run_operation(yt.VanillaSpecBuilder().spec(spec), sync=False)
    except Exception as error:
        message = str(error)
        return {"state": "rejected_before_start", "error": message,
                "passed": "mount" in message.lower() and "/tmp/work" in message}
    op.wait(check_result=False, print_progress=False, timeout=600_000)
    jobs = collect_jobs(yt, op.id)
    message = str(op.get_error() or "")
    return {"operation_id": op.id, "state": str(op.get_state()), "error": message,
            "job_ids": [job["id"] for job in jobs],
            "passed": str(op.get_state()) == "failed" and not jobs and "mount" in message.lower()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--proxy", default=os.getenv("YT_PROXY"))
    parser.add_argument("--single-table", default="//tmp/nbd_course_demo")
    parser.add_argument("--two-table", default="//tmp/nbd_course_two")
    parser.add_argument("--tag-filter", default="")
    parser.add_argument("--restrict-porto-place", action="store_true")
    parser.add_argument("--evidence-dir", default="artifacts/kt3")
    parser.add_argument("--execute", action="store_true", help="submit five jobs and one invalid spec to YT")
    args = parser.parse_args()
    if not args.proxy or not all(re.fullmatch(r"//[^\s]+", p) for p in (args.single_table, args.two_table)):
        parser.error("YT proxy and valid absolute YT table paths are required")
    token = "kt3-" + uuid.uuid4().hex
    scenarios = [
        ("AT-001", single_spec(args.single_table, token, False, args.tag_filter, args.restrict_porto_place), "KT3_AT001_MARKER_WRITTEN"),
        ("AT-002", single_spec(args.single_table, token, True, args.tag_filter, args.restrict_porto_place), "KT3_AT002_OLD_MARKER_FOUND"),
        ("AT-004", two_spec(args.two_table, token, False, args.tag_filter, args.restrict_porto_place), "KT3_AT004_TWO_VOLUMES_WRITTEN"),
        ("AT-005", two_spec(args.two_table, token, True, args.tag_filter, args.restrict_porto_place), "KT3_AT005_BOTH_OLD_MARKERS_FOUND"),
    ]
    if not args.execute:
        print(json.dumps({"proxy": args.proxy, "scenarios": [name for name, _, _ in scenarios] + ["AT-006"],
                          "tables": [args.single_table, args.two_table], "execute": False}, indent=2))
        return 0
    from yt import wrapper as yt  # Only needed for the explicit live run.
    yt.config["proxy"]["url"] = args.proxy
    for table in (args.single_table, args.two_table):
        if not yt.exists(table) or yt.get(table + "/@tablet_state") != "mounted":
            parser.error(f"backing table is absent or unmounted: {table}")
    output = {"proxy": args.proxy, "token": token, "cases": {}, "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    directory = Path(args.evidence_dir)
    directory.mkdir(parents=True, exist_ok=True)
    for name, spec, expected in scenarios:
        try:
            output["cases"][name] = run_positive(yt, spec, expected)
        except Exception as error:
            output["cases"][name] = {"passed": False, "error": repr(error)}
            break  # Preserve order: never start the next writer after a failed run.
    if all(output["cases"].get(name, {}).get("passed") for name, _, _ in scenarios):
        try:
            output["cases"]["AT-006"] = run_negative(yt, invalid_spec(args.single_table, args.tag_filter, args.restrict_porto_place))
        except Exception as error:
            output["cases"]["AT-006"] = {"passed": False, "error": repr(error)}
    output["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    target = directory / (token + ".json")
    target.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n")
    print(f"Evidence: {target}")
    for name, case in output["cases"].items():
        print(f"{name}: {'PASS' if case['passed'] else 'FAIL'}")
    return 0 if len(output["cases"]) == 5 and all(case["passed"] for case in output["cases"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
