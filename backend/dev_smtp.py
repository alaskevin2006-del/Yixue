"""Loopback SMTP sink; no relay. Runtime mail is private and gitignored."""

import argparse
import asyncio
import json
import os
import uuid
from pathlib import Path
from aiosmtpd.controller import Controller


class Sink:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    async def handle_DATA(self, server, session, envelope):
        path = self.folder / (uuid.uuid4().hex + ".eml")
        path.write_bytes(envelope.content)
        os.chmod(path, 0o600)
        return "250 Message accepted into isolated sink"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=1025)
    parser.add_argument("--directory", default=".local/mail")
    args = parser.parse_args()
    controller = Controller(Sink(args.directory), hostname="127.0.0.1", port=args.port)
    controller.start()
    print("Isolated SMTP sink ready on loopback", flush=True)
    try:
        asyncio.get_event_loop().run_forever()
    finally:
        controller.stop()
