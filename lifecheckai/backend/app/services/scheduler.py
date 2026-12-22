from __future__ import annotations

import asyncio
import errno
import os
import tempfile

if os.name == "nt":
    import msvcrt
else:
    import fcntl

from lifecheckai.backend.app.config import SCHEDULER_CITIES, SCHEDULER_INTERVAL_SECONDS
from lifecheckai.backend.app.routes.safety import get_city_safety_snapshot


LOCK_FILE = os.path.join(tempfile.gettempdir(), "lifecheckai_scheduler.lock")


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EAGAIN):
            raise
        return False
    return True


async def scheduler() -> None:
    fd = os.open(LOCK_FILE, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if not _try_lock(fd):
            print("[SCHEDULER] Another worker holds the refresh lock. Skipping.")
            return
        print("[SCHEDULER] Lock acquired. Starting refresh loop.")
        while True:
            for city in SCHEDULER_CITIES:
                try:
                    await asyncio.to_thread(get_city_safety_snapshot, city, True, refresh=True)
                except Exception as exc:
                    print(f"[SCHEDULER ERROR] {city}: {exc}")

            await asyncio.sleep(SCHEDULER_INTERVAL_SECONDS)
    finally:
        os.close(fd)
