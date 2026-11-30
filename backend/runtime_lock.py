"""POSIX advisory guard shared by every App/maintenance process and offline tools."""

import fcntl
import os


def acquire(root, *, exclusive=False):
    fd = os.open(root / ".runtime.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    handle = os.fdopen(fd, "a+")
    try:
        fcntl.flock(
            handle, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB
        )
        if not exclusive and (root / ".restore-in-progress").exists():
            raise RuntimeError("Incomplete restore: refuse App startup")
    except BlockingIOError as exc:
        handle.close()
        message = (
            "writers are running; stop all App/maintenance processes"
            if exclusive
            else "offline operation in progress"
        )
        raise RuntimeError(message) from exc
    except Exception:
        handle.close()
        raise
    return handle  # Caller holds this for its whole process/operation lifetime.
