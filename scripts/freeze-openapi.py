"""Export/check OpenAPI without using an existing database or SMTP connection."""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
parser = argparse.ArgumentParser()
parser.add_argument("--check", action="store_true")
args = parser.parse_args()
for name in list(os.environ):
    if name.startswith("YIXUE_"):
        del os.environ[name]
with tempfile.TemporaryDirectory(prefix="yixue-schema-") as directory:
    os.environ["YIXUE_DATA_DIR"] = directory
    from backend.app import app

    generated = app.openapi()
    target = root / "openapi.json"
    if args.check:
        if json.loads(target.read_text()) != generated:
            raise SystemExit("Frozen OpenAPI drift: run scripts/freeze-openapi.py")
        print("Frozen OpenAPI matches runtime: %d paths" % len(generated["paths"]))
    else:
        target.write_text(json.dumps(generated, ensure_ascii=False, indent=2) + "\n")
