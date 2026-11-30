"""Small controlled diagnostics; profile_load_v1.py instruments the full load.

All servers, fixture DBs and SMTP are fresh temporary loopback-only instances.
Diagnostic samples are NOT the 1000-search acceptance workload. No remote URL.
"""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time

import load_v1 as load
from load_v1 import Server, data, taxonomy, upload, fields, httpx, ROOT


class ProfileServer(Server):
    def start(self):
        self.env["YIXUE_PROFILE_OUTPUT"] = str(self.folder / "timings.jsonl")
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "scripts.profile_v1_server:app",
             "--host", "127.0.0.1", "--port", str(self.port), "--no-access-log"],
            cwd=ROOT, env=self.env, stdout=self.log, stderr=self.log)
        for _ in range(100):
            try:
                if httpx.get(self.url + "/healthz", trust_env=False).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.05)
        raise RuntimeError("Diagnostic server failed; inspect temporary server log")


async def probe(server, sessions, targets):
    clients = [httpx.AsyncClient(base_url=server.url,
        cookies={"yixue_session": token}, trust_env=False, timeout=30,
        limits=httpx.Limits(max_connections=1, max_keepalive_connections=1))
        for _, token in sessions]
    result = []
    try:
        for i, client in enumerate(clients):
            assert data(await client.get("/api/v1/auth/me"))["id"] == sessions[i][0]
        for users in (1, 100):
            for label, path, query in targets:
                # Warm connections; separate from timed samples.
                await asyncio.gather(*(c.get("/__probe/bare") for c in clients[:users]))
                events = []
                for cycle in range(30 if users == 1 else 3):
                    start = time.perf_counter() + 0.05
                    async def one(i):
                        await asyncio.sleep(max(0, start - time.perf_counter()))
                        ident = "%s-%d-%d-%d" % (label, users, cycle, i)
                        begin = time.perf_counter()
                        response = await clients[i].get(path, params=query,
                            headers={"x-probe-id": ident})
                        elapsed = (time.perf_counter() - begin) * 1000
                        assert response.status_code == 200
                        payload = response.json()
                        if label == "session":
                            assert payload["data"]["id"] == sessions[i][0]
                        if label == "search":
                            assert payload["data"]["total"] == 1
                        events.append({"id": ident, "latency_ms": elapsed,
                                       "status": response.status_code})
                    cpu = time.process_time()
                    await asyncio.gather(*(one(i) for i in range(users)))
                    events[-1]["batch_client_cpu_ms"] = (time.process_time() - cpu) * 1000
                    await asyncio.sleep(0.1)
                result.append({"operation": label, "users": users,
                               "requests": len(events), "events": events,
                               **load.percentiles([e["latency_ms"] for e in events])})
                print(json.dumps({k: v for k, v in result[-1].items() if k != "events"}), flush=True)
    finally:
        await asyncio.gather(*(c.aclose() for c in clients))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Preserve prior results: output exists")
    result = {"scope": "diagnostic only; not acceptance", "baseline": subprocess.check_output(
        ["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip(), "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in list((ROOT / "backend").glob("*.py")) + [Path(__file__), ROOT / "scripts/profile_v1_server.py"]}}
    with tempfile.TemporaryDirectory(prefix="yixue-profile-") as directory:
        folder = Path(directory)
        server = ProfileServer(folder)
        try:
            admin = server.login("admin@example.test")
            tax = taxonomy(admin)
            _, state = upload(admin, load.synthetic_pdf(1024, 0))
            # Same schema and title trace as load fixture, fresh actual HTTP writes.
            for i in range(1000):
                data(admin.post("/admin/resources", json={**fields(tax, state["file_id"]),
                    "title": "Load-%05d" % i}, headers={"Idempotency-Key": "profile-%d" % i}), 201)
            sessions = []
            with sqlite3.connect(folder / "data/v1.sqlite3") as db:
                for i in range(100):
                    ident, token = "profile-user-%03d" % i, secrets.token_urlsafe(32)
                    db.execute("INSERT INTO users(id,email,role) VALUES(?,?,?)",
                               (ident, "profile-%03d@example.test" % i, "user"))
                    db.execute("INSERT INTO sessions VALUES(?,?,?)",
                               (hashlib.sha256(token.encode()).hexdigest(), ident, time.time() + 3600))
                    sessions.append((ident, token))
            result["stages"] = asyncio.run(probe(server, sessions, [
                ("bare", "/__probe/bare", {}),
                ("async", "/__probe/async", {}),
                ("thread", "/__probe/thread", {}),
                ("session", "/api/v1/auth/me", {}),
                ("search", "/api/v1/resources", {"keyword": "Load-00037", "page_size": 20, "sort": "latest"}),
            ]))
            # Single process, no HTTP/client/thread-pool/other DB activity: isolate CPU.
            cpu_probe = r"""
import cProfile, json, pstats, time
from backend import core, domain
from starlette.datastructures import QueryParams
query = QueryParams({"keyword": "Load-00037", "sort": "latest"})
profiler = cProfile.Profile()
wall, cpu = time.perf_counter(), time.process_time()
profiler.enable()
for _ in range(100):
    with core.db() as conn:
        found = domain.filtered(conn, core.rows(conn, "resource"), query)
        assert len(found) == 1
profiler.disable()
wall, cpu = time.perf_counter() - wall, time.process_time() - cpu
stats = pstats.Stats(profiler)
rows = []
for (filename, lineno, name), (cc, nc, tt, ct, callers) in stats.stats.items():
    rows.append({"function": filename.rsplit("/", 1)[-1] + ":" + str(lineno) + ":" + name,
                 "calls": nc, "self_seconds": tt, "cumulative_seconds": ct})
print(json.dumps({"iterations": 100, "wall_seconds": wall, "cpu_seconds": cpu,
                  "functions": sorted(rows, key=lambda r: r["cumulative_seconds"], reverse=True)[:30]}))
"""
            result["isolated_cpu_profile"] = json.loads(subprocess.check_output(
                [sys.executable, "-c", cpu_probe], cwd=ROOT, env=server.env, text=True))
            admin.close()
        finally:
            server.close()
        records = [json.loads(line) for line in (folder / "timings.jsonl").read_text().splitlines()]
        by_id = {r["id"]: r for r in records}
        for stage in result["stages"]:
            for event in stage["events"]:
                event["server"] = by_id[event["id"]]
            names = sorted(set().union(*(e["server"].keys() for e in stage["events"])))
            stage["server_metrics"] = {n: load.percentiles([e["server"].get(n, 0) for e in stage["events"]])
                for n in names if n != "id"}
            print(json.dumps({"operation": stage["operation"], "users": stage["users"],
                              "server_metrics": stage["server_metrics"]}), flush=True)
    result["temporary_state_removed"] = not folder.exists()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
