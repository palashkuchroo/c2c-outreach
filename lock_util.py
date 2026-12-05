"""
lock_util.py
Mutex for MS Word COM work (DOCX -> PDF). A thread lock guards this process and a
lock file guards other processes, so two conversions never drive Word at the same time.
"""
import os
import threading
import time
from contextlib import contextmanager

from db import SCRATCH_DIR

LOCK_PATH = os.path.join(SCRATCH_DIR, "word_com.lock")
_thread_lock = threading.Lock()


@contextmanager
def word_lock(timeout=300, stale_after=600):
    """Waits up to `timeout` seconds. A lock file older than `stale_after` seconds is treated
    as left behind by a crashed run and removed."""
    os.makedirs(SCRATCH_DIR, exist_ok=True)
    if not _thread_lock.acquire(timeout=timeout):
        raise TimeoutError("Word COM lock busy (thread)")
    fd = None
    try:
        start = time.time()
        while True:
            try:
                fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, str(os.getpid()).encode())
                break
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(LOCK_PATH) > stale_after:
                        os.remove(LOCK_PATH)
                        continue
                except FileNotFoundError:
                    continue
                if time.time() - start > timeout:
                    raise TimeoutError("Word COM lock busy (another process)")
                time.sleep(0.5)
        yield
    finally:
        if fd is not None:
            os.close(fd)
            try:
                os.remove(LOCK_PATH)
            except FileNotFoundError:
                pass
        _thread_lock.release()
