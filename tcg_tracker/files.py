"""Locked, durable, all-or-nothing access to the files in a data directory.

Every writer of the data files, in any thread or process, holds the directory
lock for its whole read-modify-write. A change to several files is buffered,
recorded in a journal and then applied. The durable journal is the commit point:
if the process or machine stops while applying it, whoever takes the lock next
finishes the change before reading or writing anything, so recovery can never
overwrite a later write.
"""

import base64
import errno
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
    import msvcrt

LOCK_FILE = ".data.lock"
JOURNAL_FILE = ".pending-write.json"
LOCK_TIMEOUT_SECONDS = 30
BUSY_MESSAGE = "Tracker data is busy; try again"


class _Directory:
    def __init__(self, path):
        self.path = path
        self.thread_lock = threading.RLock()
        self.owner = None
        self.pending = None


_directories = {}
_directories_guard = threading.Lock()
if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_directories.clear)


def _directory(data_dir):
    path = Path(os.path.realpath(data_dir))
    with _directories_guard:
        return _directories.setdefault(path, _Directory(path))


def _target(path):
    """Resolve the parent only, so that replacing a path behaves like os.replace."""
    path = Path(os.path.abspath(path))
    return Path(os.path.realpath(path.parent)) / path.name


@contextmanager
def locked(data_dir, timeout=LOCK_TIMEOUT_SECONDS):
    """Hold the data directory lock. Re-entrant within a thread."""
    directory = _directory(data_dir)
    deadline = time.monotonic() + timeout
    if not directory.thread_lock.acquire(timeout=timeout):
        raise RuntimeError(BUSY_MESSAGE)
    try:
        if directory.owner is not None:
            yield directory
            return
        ensure_directory(directory.path)
        descriptor = _open_lock_file(directory.path / LOCK_FILE)
        try:
            _lock_descriptor(descriptor, deadline)
            try:
                directory.owner = threading.get_ident()
                _recover(directory)
                yield directory
            finally:
                directory.owner = None
                _unlock_descriptor(descriptor)
        finally:
            os.close(descriptor)
    finally:
        directory.thread_lock.release()


@contextmanager
def transaction(data_dir):
    """Lock, and publish every write made inside the block together or not at all."""
    with locked(data_dir) as directory:
        if directory.pending is not None:
            yield
            return
        directory.pending = {}
        try:
            yield
            pending = directory.pending
        finally:
            directory.pending = None
        _commit(directory, pending)


def read(data_dir, path):
    """Return the bytes of a file, including this thread's uncommitted write, or None."""
    directory = _directory(data_dir)
    if directory.owner == threading.get_ident() and directory.pending is not None:
        content = directory.pending.get(_target(path))
        if content is not None:
            return content
    try:
        return Path(path).read_bytes()
    except FileNotFoundError:
        return None


def write(data_dir, path, content):
    with locked(data_dir) as directory:
        if directory.pending is None:
            durable_write(path, content)
        else:
            directory.pending[_target(path)] = content


def durable_write(path, content):
    """Atomically replace a file and make both its contents and its name durable."""
    path = Path(path)
    ensure_directory(path.parent)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "xb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    _sync_directory(path.parent)


def ensure_directory(path):
    path = Path(path)
    if path.is_dir():
        return
    ensure_directory(path.parent)
    path.mkdir(exist_ok=True)
    _sync_directory(path.parent)


def _sync_directory(path):
    if os.name == "nt":  # pragma: no cover - directories cannot be opened on Windows
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    except OSError as exc:
        if exc.errno not in (errno.EINVAL, errno.ENOTSUP):
            raise
    finally:
        os.close(descriptor)


def _commit(directory, pending):
    if len(pending) <= 1:
        # A single atomic replacement needs no journal.
        for path, content in pending.items():
            durable_write(path, content)
        return
    files = {}
    for path, content in pending.items():
        # Relative names let processes that mount the directory elsewhere recover it.
        inside = path.is_relative_to(directory.path)
        name = path.relative_to(directory.path).as_posix() if inside else str(path)
        files[name] = base64.b64encode(content).decode("ascii")
    durable_write(directory.path / JOURNAL_FILE, json.dumps(files).encode("utf-8"))
    _recover(directory)


def _recover(directory):
    """Apply a committed journal. Safe to repeat after any interruption."""
    journal = directory.path / JOURNAL_FILE
    try:
        files = json.loads(journal.read_bytes())
    except FileNotFoundError:
        return
    # The journal's name must be durable before any file it describes changes.
    _sync_directory(directory.path)
    for name, content in files.items():
        durable_write(directory.path / name, base64.b64decode(content))
    journal.unlink()
    _sync_directory(directory.path)


def _open_lock_file(path):
    try:
        return os.open(path, os.O_CREAT | os.O_RDWR, 0o666)
    except PermissionError:
        # Created by another user that shares the directory; flock needs no write access.
        return os.open(path, os.O_RDONLY)


def _lock_descriptor(descriptor, deadline):
    while True:
        try:
            if fcntl:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:  # pragma: no cover - Windows
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if time.monotonic() >= deadline:
                raise RuntimeError(BUSY_MESSAGE) from None
            time.sleep(0.02)


def _unlock_descriptor(descriptor):
    if fcntl:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
    else:  # pragma: no cover - Windows
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
