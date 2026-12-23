"""One engine at a time looks after a data folder.

Restart recovery marks unfinished jobs as interrupted and removes unreferenced files. A second engine started on the
same folder, for example by hand while the login service runs, must not do that to the first one's work: it gets
this far before it learns that the port is taken.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import IO

try:
    import fcntl
except ImportError:  # no advisory locks on this system, so behave as if this engine is the only one
    fcntl = None

logger = logging.getLogger("backend.app")


def claim(data_dir: Path) -> tuple[bool, IO[str] | None]:
    """Whether this engine owns `data_dir`, and the handle to close when it stops. The system frees it on a crash."""
    if fcntl is None:
        return True, None
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = open(data_dir / "engine.lock", "a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        logger.warning("Another engine is using this data folder, so restart recovery and clean-up are left to it")
        return False, None
    return True, handle
