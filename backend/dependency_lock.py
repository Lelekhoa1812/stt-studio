"""Refuse to start when the installed packages differ from `backend/requirements.lock`.

The lock pins every runtime package with its hashes. The app compares each locked name with the installed version
at startup, so an upgrade made by hand, or a partial install, cannot run unnoticed. The check reads metadata only;
pip checks the hashes when it installs.
"""
import re
from importlib import metadata
from pathlib import Path
from typing import Callable

LOCK_FILE = Path(__file__).resolve().parent / "requirements.lock"
RESTORE = "backend/.venv/bin/python -m pip install --require-hashes -r backend/requirements.lock"
_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s\\]+)")


class LockMismatch(RuntimeError):
    """The installed packages do not match the lock file."""


def _normal(name: str) -> str:
    """The name form pip compares: lower case, with runs of '-', '_' and '.' as one '-'."""
    return re.sub(r"[-_.]+", "-", name).lower()


def locked_versions(text: str) -> dict[str, str]:
    """Package name to pinned version, for every `name==version` line of a pip requirements lock."""
    pins: dict[str, str] = {}
    for line in text.splitlines():
        match = _PIN.match(line)
        if match:
            pins[_normal(match.group(1))] = match.group(2)
    return pins


def installed_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def check(lock_text: str | None = None, installed: Callable[[str], str | None] = installed_version) -> int:
    """Return how many locked packages match. Raise LockMismatch with the fix when any differ or are missing."""
    if lock_text is None:
        if not LOCK_FILE.is_file():
            raise LockMismatch("backend/requirements.lock is missing, so the installed packages cannot be checked. "
                               "Restore the repository's lock file, then restart the app with ./scripts/start.sh.")
        lock_text = LOCK_FILE.read_text(encoding="utf-8")
    problems = []
    pins = locked_versions(lock_text)
    for name, wanted in sorted(pins.items()):
        found = installed(name)
        if found is None:
            problems.append(f"{name} is not installed (the lock says {wanted})")
        elif found != wanted:
            problems.append(f"{name} is {found}, the lock says {wanted}")
    if problems:
        listed = "; ".join(problems[:6]) + ("; and more" if len(problems) > 6 else "")
        raise LockMismatch(f"The installed packages do not match backend/requirements.lock: {listed}. "
                           f"Restore the locked versions with `{RESTORE}`, then restart the app with ./scripts/start.sh.")
    return len(pins)
