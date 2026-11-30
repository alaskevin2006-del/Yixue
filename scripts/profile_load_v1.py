"""Instrument the ORIGINAL load runner; all workload arguments pass through.

Writes separate server timings beside the requested output. Diagnostic timings
add overhead and do not replace uninstrumented acceptance results.
"""
import json
from pathlib import Path
import sys

import load_v1 as load
from profile_v1 import ProfileServer

original_phase = load.run_phase
output = Path(sys.argv[sys.argv.index("--output") + 1])
profile_output = output.with_suffix(".server.jsonl")
if profile_output.exists():
    raise SystemExit("Preserve prior server timings: output exists")


class CapturedServer(ProfileServer):
    def close(self):
        super().close()
        profile_output.write_bytes((self.folder / "timings.jsonl").read_bytes())


async def measured_phase(name, clients, *args):
    counter = 0
    async def tag(request):
        nonlocal counter
        request.headers["x-probe-id"] = "%s-%d" % (name, counter)
        counter += 1
    for client in clients:
        client.event_hooks["request"].append(tag)
    try:
        return await original_phase(name, clients, *args)
    finally:
        for client in clients:
            client.event_hooks["request"].remove(tag)


load.Server = CapturedServer
load.run_phase = measured_phase
raise SystemExit(load.main())
