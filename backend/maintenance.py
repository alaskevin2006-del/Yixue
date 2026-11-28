"""Explicit local maintenance: remove only expired unreferenced uploads and tokens."""

import time
from .core import db, rows, FILES


def cleanup():
    now = time.time()
    count = 0
    with db() as c:
        used = {ident for r in rows(c, "resource") for ident in r["file_ids"]}
        for obj in rows(c, "upload"):
            if obj["id"] not in used and obj["expires"] < now - 86400:
                (FILES / obj["id"]).unlink(missing_ok=True)
                c.execute(
                    "DELETE FROM objects WHERE kind=? AND id=?", ("upload", obj["id"])
                )
                count += 1
        for table in ("sessions", "grants", "pending_registrations"):
            c.execute("DELETE FROM " + table + " WHERE expires<?", (now,))
        c.execute("DELETE FROM challenges WHERE expires<?", (now - 86400,))
        known = {x["id"] for x in rows(c, "upload")}
        for path in FILES.iterdir():
            if (
                path.name not in known
                and path.is_file()
                and path.stat().st_mtime < now - 86400
            ):
                path.unlink()
                count += 1
    return count


if __name__ == "__main__":
    print("Removed expired unreferenced files:", cleanup())
