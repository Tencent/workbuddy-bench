"""Safe host-side file I/O for container-shared agent log directories.

Harbor bind-mounts ``<trial>/agent`` into the container at ``/logs/agent`` as
writable by the agent user. When the host later reads stream-json output or
writes ``trajectory.json`` in that directory, following a container-planted
symlink would cross the container→host boundary (CWE-59). These helpers refuse
symlinks and non-regular files on read, and replace targets atomically on write.
"""

from __future__ import annotations

import errno
import os
import stat
import tempfile
from pathlib import Path


def read_text_nofollow(path: Path) -> str:
    """Read a UTF-8 regular file without following symlinks or blocking on FIFOs."""
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
    )
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise OSError(errno.EINVAL, "Not a regular file", str(path))
        with os.fdopen(fd, "r", encoding="utf-8", errors="replace") as fh:
            fd = -1
            return fh.read()
    finally:
        if fd >= 0:
            os.close(fd)


def write_text_nofollow(path: Path, content: str) -> None:
    """Write UTF-8 text atomically without following a symlink at ``path``."""
    fd, tmp_name = tempfile.mkstemp(
        dir=path.parent,
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    try:
        os.fchmod(fd, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fd = -1
            fh.write(content)
        os.replace(tmp_name, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
