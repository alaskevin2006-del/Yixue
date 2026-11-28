"""Operator-only CLI for the isolated sink. No public mailbox or OTP endpoint."""

import argparse
from pathlib import Path
from email import policy
from email.parser import BytesParser

p = argparse.ArgumentParser()
p.add_argument("email")
p.add_argument("--directory", default=".local/mail")
args = p.parse_args()
if not args.email.endswith("@example.test"):
    raise SystemExit("Synthetic recipients only")
for path in sorted(
    Path(args.directory).glob("*.eml"), key=lambda p: p.stat().st_mtime, reverse=True
):
    msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
    if msg["To"] == args.email:
        print(msg.get_body(preferencelist=("plain",)).get_content())
        break
else:
    raise SystemExit("No message received")
