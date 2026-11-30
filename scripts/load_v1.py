"""Isolated loopback load runner. No target URL option; never uses existing data.

100 pre-issued test-only user sessions are verified through auth/me. One fixture
administrator uses the existing real loopback SMTP/OTP flow. No login-rate-limit
changes. Each phase replays the same scheduled search/detail plan; mixed adds
fresh download authorization and full-body transfer. No retries or dropped slots.
"""

import argparse
import asyncio
from collections import Counter
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import platform
import random
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/v1"))
from conftest import Server, data, taxonomy, upload, fields
import httpx
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject


def percentiles(values):
    ordered = sorted(values)
    return {
        name: round(ordered[math.ceil(len(ordered) * q) - 1], 3) if ordered else None
        for name, q in (("p50_ms", 0.5), ("p95_ms", 0.95), ("p99_ms", 0.99))
    }


def summarize(events, elapsed, expected, mixed):
    operations = {}
    for op in ("search", "detail", "authorize", "download"):
        rows = [event for event in events if event["operation"] == op]
        operations[op] = {
            "attempted": len(rows),
            "valid_success": sum(not e["error"] for e in rows),
            "http_codes": dict(
                Counter(str(e["status"]) for e in rows if e["status"] is not None)
            ),
            "errors": dict(Counter(e["error"] for e in rows if e["error"])),
            "bytes_received": sum(e["bytes"] for e in rows),
            "actual_ops_per_second": round(len(rows) / elapsed, 3),
            **percentiles([e["latency_ms"] for e in rows]),
        }
    search = operations["search"]
    measured = expected > 0 and search["attempted"] == expected
    target = (
        measured and search["valid_success"] == expected and search["p95_ms"] <= 300
    )
    required = (
        ("search", "detail", "authorize", "download") if mixed else ("search", "detail")
    )
    complete = expected > 0 and all(
        operations[op]["valid_success"] == expected for op in required
    )
    return {
        "operations": operations,
        "requests": len(events),
        "actual_http_ops_per_second": round(len(events) / elapsed, 3),
        "errors": sum(bool(e["error"]) for e in events),
        "all_http_latency": percentiles([e["latency_ms"] for e in events]),
        "complete_valid_workload": complete,
        "search_p95_le_300ms": bool(target),
    }


def synthetic_pdf(kib, serial):
    writer = PdfWriter()
    page = writer.add_blank_page(width=300, height=400)
    stream = DecodedStreamObject()
    # Inert PDF comments, uncompressed; no active content or external material.
    line = ("%% synthetic load file %02d " % serial).encode()
    stream.set_data((line + b"x" * 80 + b"\n") * (kib * 1024 // (len(line) + 81) + 1))
    page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


async def run_phase(name, clients, resources, sources, args):
    mixed = name == "mixed"
    expected = args.users * args.cycles
    sample_slots = set(
        random.Random(args.seed).sample(range(expected), min(100, expected))
    )
    events, timeline, samples = [], [], []
    inflight = 0
    peak = 0
    live = 0
    recent = {}
    completed_users = set()
    ready = asyncio.Event()
    finish = asyncio.Event()
    start = time.perf_counter() + 0.25

    async def request(client, user, cycle, op, method, path, check, **kwargs):
        nonlocal inflight, peak
        begin = time.perf_counter()
        inflight += 1
        peak = max(peak, inflight)
        recent[user] = begin
        response = None
        error = None
        try:
            response = await client.request(method, path, **kwargs)
            if response.status_code != 200:
                error = "HTTP_%d" % response.status_code
            else:
                check(response)
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            error = type(exc).__name__
        except Exception as exc:
            error = "INVALID_RESPONSE_" + type(exc).__name__
        finally:
            end = time.perf_counter()
            inflight -= 1
        events.append(
            {
                "user": user,
                "cycle": cycle,
                "operation": op,
                "started_seconds": round(begin - start, 6),
                "latency_ms": round((end - begin) * 1000, 6),
                "status": response.status_code if response is not None else None,
                "bytes": len(response.content) if response is not None else 0,
                "error": error,
            }
        )
        return response if error is None else None

    def envelope(response):
        payload = response.json()
        assert payload["code"] == "OK"
        return payload["data"]

    async def user_job(user, client):
        nonlocal live
        live += 1
        if live == args.users:
            ready.set()
        await ready.wait()
        for cycle in range(args.cycles):
            slot = cycle * args.users + user
            planned = (
                start
                + cycle * args.period
                + (
                    user * args.period / args.users
                    if args.arrival == "staggered"
                    else 0
                )
            )
            await asyncio.sleep(max(0, planned - time.perf_counter()))
            lateness.append(max(0, time.perf_counter() - planned) * 1000)
            resource = resources[(user * 37 + cycle * 13) % len(resources)]

            def check_search(response):
                result = envelope(response)
                assert result["total"] == 1 and [
                    item["id"] for item in result["items"]
                ] == [resource["id"]]

            def check_detail(response):
                assert envelope(response)["id"] == resource["id"]

            await request(
                client,
                user,
                cycle,
                "search",
                "GET",
                "/resources",
                check_search,
                params={
                    "keyword": resource["title"],
                    "page_size": 20,
                    "sort": "latest",
                },
            )
            await request(
                client,
                user,
                cycle,
                "detail",
                "GET",
                "/resources/" + resource["id"],
                check_detail,
            )
            if mixed:
                file = resource["files"][0]
                grant = {}

                def check_grant(response):
                    grant.update(envelope(response))
                    assert grant["size_bytes"] == sources[file["id"]]["size"]
                    parsed = urlsplit(grant["url"])
                    # Accept only the exact local API-relative capability route.
                    assert (
                        not parsed.scheme
                        and not parsed.netloc
                        and parsed.path.startswith("/api/v1/file-content/")
                    )

                authorized = await request(
                    client,
                    user,
                    cycle,
                    "authorize",
                    "POST",
                    "/files/" + file["id"] + "/download",
                    check_grant,
                    json={"resource_id": resource["id"]},
                )
                if authorized is not None:

                    def check_download(response):
                        source = sources[file["id"]]
                        assert len(response.content) == source["size"]
                        assert int(response.headers["content-length"]) == source["size"]
                        assert response.headers["content-type"].startswith(
                            "application/pdf"
                        )
                        if slot in sample_slots:
                            actual = hashlib.sha256(response.content).hexdigest()
                            samples.append(
                                {
                                    "user": user,
                                    "cycle": cycle,
                                    "fixture": source["serial"],
                                    "bytes": len(response.content),
                                    "expected_sha256": source["sha256"],
                                    "received_sha256": actual,
                                    "match": actual == source["sha256"],
                                }
                            )
                            assert actual == source["sha256"]

                    await request(
                        client,
                        user,
                        cycle,
                        "download",
                        "GET",
                        grant["url"].removeprefix("/api/v1"),
                        check_download,
                    )
        completed_users.add(user)
        live -= 1

    async def monitor():
        await ready.wait()
        while not finish.is_set():
            now = time.perf_counter()
            timeline.append(
                {
                    "seconds": round(now - start, 3),
                    "live_user_tasks": live,
                    "inflight_http": inflight,
                    "users_started_request_last_5s": sum(
                        now - t <= 5 for t in recent.values()
                    ),
                }
            )
            await asyncio.sleep(0.1)

    lateness = []
    monitor_task = asyncio.create_task(monitor())
    await asyncio.gather(*(user_job(i, c) for i, c in enumerate(clients)))
    elapsed = time.perf_counter() - start
    finish.set()
    await monitor_task
    summary = summarize(events, elapsed, expected, mixed)
    hashes_ok = (
        (len(samples) == len(sample_slots) and all(s["match"] for s in samples))
        if mixed
        else None
    )
    summary.update(
        {
            "name": name,
            "scheduled_seconds": args.cycles * args.period,
            "actual_seconds": round(elapsed, 6),
            "scheduled_users": args.users,
            "distinct_users_with_http": len({e["user"] for e in events}),
            "completed_user_tasks": len(completed_users),
            "peak_live_user_tasks": max(t["live_user_tasks"] for t in timeline),
            "peak_inflight_http": peak,
            "max_users_active_in_5s_window": max(
                t["users_started_request_last_5s"] for t in timeline
            ),
            "scheduled_search_ops_per_second": args.users / args.period,
            "schedule_lateness": percentiles(lateness),
            "sampled_full_downloads": len(samples),
            "expected_sampled_downloads": len(sample_slots) if mixed else 0,
            "independent_sample_hashes_match": hashes_ok,
            "sha256_samples": samples,
            "concurrency_timeline_100ms": timeline,
            "request_events": events,
        }
    )
    summary["local_target_pass"] = (
        summary["complete_valid_workload"]
        and summary["search_p95_le_300ms"]
        and (hashes_ok if mixed else True)
    )
    return summary


async def exercise(server, sessions, resources, sources, args, result, target):
    clients = [
        httpx.AsyncClient(
            base_url=server.url + "/api/v1",
            cookies={"yixue_session": token},
            trust_env=False,
            timeout=30,
            limits=httpx.Limits(max_connections=1, max_keepalive_connections=1),
        )
        for _, token in sessions
    ]
    try:

        async def verify(index):
            response = await clients[index].get("/auth/me")
            assert (
                response.status_code == 200
                and response.json()["data"]["id"] == sessions[index][0]
            )
            assert response.json()["data"]["role"] == "user"

        await asyncio.gather(*(verify(i) for i in range(args.users)))
        result["verified_distinct_sessions"] = args.users
        # Warm both metadata and one real grant/full transfer outside measured phases.
        item = resources[0]
        await clients[0].get("/resources", params={"keyword": item["title"]})
        await clients[0].get("/resources/" + item["id"])
        grant = await clients[0].post(
            "/files/" + item["files"][0]["id"] + "/download",
            json={"resource_id": item["id"]},
        )
        assert grant.status_code == 200
        download = await clients[0].get(
            grant.json()["data"]["url"].removeprefix("/api/v1")
        )
        assert (
            download.status_code == 200
            and hashlib.sha256(download.content).hexdigest()
            == sources[item["files"][0]["id"]]["sha256"]
        )
        for name in args.order.split(","):
            phase = await run_phase(name, clients, resources, sources, args)
            await asyncio.gather(*(verify(i) for i in range(args.users)))
            phase["sessions_still_valid_after_phase"] = args.users
            result["phases"].append(phase)
            target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
            print(
                json.dumps(
                    {
                        "phase": name,
                        "search": phase["operations"]["search"],
                        "peak_inflight_http": phase["peak_inflight_http"],
                        "downloads": phase["operations"]["download"]["valid_success"],
                        "actual_seconds": phase["actual_seconds"],
                        "local_target_pass": phase["local_target_pass"],
                    }
                ),
                flush=True,
            )
            await asyncio.sleep(1)
    finally:
        await asyncio.gather(*(client.aclose() for client in clients))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--resources", type=int, default=1000)
    parser.add_argument("--files", type=int, default=10)
    parser.add_argument("--pdf-kib", type=int, default=1024)
    parser.add_argument("--cycles", type=int, default=10)
    parser.add_argument("--period", type=float, default=2)
    parser.add_argument("--seed", type=int, default=20261130)
    parser.add_argument(
        "--arrival", choices=["staggered", "burst"], default="staggered"
    )
    parser.add_argument(
        "--order", choices=["control,mixed", "mixed,control"], default="control,mixed"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not (
        1 <= args.users <= 100
        and 1 <= args.resources <= 5000
        and 1 <= args.files <= 50
        and 1 <= args.pdf_kib <= 4096
        and 1 <= args.cycles <= 60
        and 0.5 <= args.period <= 60
    ):
        parser.error(
            "Use bounded local load: users1..100/resources1..5000/files1..50/pdf1..4096KiB/cycles1..60/period.5..60s"
        )
    target = args.output.resolve()
    if target.exists():
        parser.error("Output exists; use a new path to preserve prior evidence")
    target.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "date_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Mac loopback only; NOT production/campus-delivery acceptance",
        "status": "RUNNING",
        "commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "backend_source_sha256": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in (
                "backend/core.py",
                "backend/app.py",
                "backend/domain.py",
                "backend/files.py",
                "backend/auth.py",
            )
        },
        "backend_diff_sha256": hashlib.sha256(
            subprocess.check_output(["git", "diff", "HEAD", "--", "backend"], cwd=ROOT)
        ).hexdigest(),
        "host": {
            "system": platform.system(),
            "machine": platform.machine(),
            "cpu_count": os.cpu_count(),
            "python": platform.python_version(),
        },
        "parameters": {k: v for k, v in vars(args).items() if k != "output"},
        "phases": [],
        "sessions": "100 or configured unique test users pre-issued into fresh temporary DB only; every session checked via auth/me; no auth limiter changes",
        "load_model": "fixed schedules (configured staggered or burst), one sequential task per user; no retries/dropped slots; mixed adds fresh grant+complete GET after same search/detail; lateness and achieved rates reported",
        "online_definition": "verified sessions, live user tasks and 5-second activity window are distinct from measured in-flight HTTP",
        "production_verified": False,
    }
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="yixue-load-") as directory:
        folder = Path(directory)
        server = Server(folder)
        try:
            assert urlsplit(server.url).hostname == "127.0.0.1"
            admin = server.login("admin@example.test")
            tax = taxonomy(admin)
            sources = {}
            for serial in range(args.files):
                content = synthetic_pdf(args.pdf_kib, serial)
                _, state = upload(admin, content, "load-%02d.pdf" % serial)
                sources[state["file_id"]] = {
                    "size": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "serial": serial,
                }
            resources = []
            file_ids = list(sources)
            for i in range(args.resources):
                resources.append(
                    data(
                        admin.post(
                            "/admin/resources",
                            json={
                                **fields(tax, file_ids[i % args.files]),
                                "title": "Load-%05d" % i,
                            },
                            headers={"Idempotency-Key": "load-%d" % i},
                        ),
                        201,
                    )
                )
            sessions = []
            with sqlite3.connect(folder / "data/v1.sqlite3") as db:
                for i in range(args.users):
                    ident, token = "load-user-%03d" % i, secrets.token_urlsafe(32)
                    db.execute(
                        "INSERT INTO users(id,email,role,display_name) VALUES(?,?,?,?)",
                        (
                            ident,
                            "load-%03d@example.test" % i,
                            "user",
                            "Synthetic load user",
                        ),
                    )
                    db.execute(
                        "INSERT INTO sessions VALUES(?,?,?)",
                        (
                            hashlib.sha256(token.encode()).hexdigest(),
                            ident,
                            time.time() + 3600,
                        ),
                    )
                    sessions.append((ident, token))
            result["dataset"] = {
                "resource_count": len(resources),
                "distinct_pdf_files": len(sources),
                "pdf_sizes_bytes": [s["size"] for s in sources.values()],
                "unique_source_bytes": sum(s["size"] for s in sources.values()),
                "file_sharing": "round-robin references; repeated downloads exercise hot files, not a cold unique corpus",
            }
            print(
                "Isolated setup ready: %d independent sessions / %d resources / %d synthetic PDFs"
                % (args.users, args.resources, args.files),
                flush=True,
            )
            asyncio.run(
                exercise(server, sessions, resources, sources, args, result, target)
            )
            admin.close()
        finally:
            server.close()
    result["temporary_state_removed"] = not folder.exists()
    result["total_wall_seconds"] = round(time.perf_counter() - started, 3)
    result["status"] = "COMPLETE"
    result["local_target_pass"] = len(result["phases"]) == 2 and all(
        phase["local_target_pass"] for phase in result["phases"]
    )
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(
        "COMPLETE: local_target_pass=%s; temporary state removed=%s"
        % (result["local_target_pass"], result["temporary_state_removed"]),
        flush=True,
    )

    return 0 if result["local_target_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
