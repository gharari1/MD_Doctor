"""Protection of the run's own records against the agent under test (review R1, finding 3).

  * The task's public files are hashed from the task's source folder before the agent starts, and `changed` is
    computed against those hashes, held in the harness's memory, never against a copy the agent could reach.
    The `given/` copy in the run directory is checked against the same hashes afterwards.
  * The event log (`events.jsonl`) carries the BSD append-only flag (`chflags uappnd`) while the agent runs, and the
    kernel sandbox denies changing file flags on it. Lines can be added, not changed, removed or truncated, and the
    file cannot be renamed or deleted. The harness clears the flag only after the manifest is written (R1 re-check
  2, finding 2), when no process of the run is alive.
  * What a run left is read without following links and without opening special files (read_regular,
    regular_file, copy_tree_plain, unusual_entries; R1 re-check 2, finding 4).
"""
from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

from .settings import sha256_file

UF_APPEND = getattr(stat, "UF_APPEND", 0x4)


def hash_files(root: Path, names) -> dict:
    return {rel: sha256_file(Path(root) / rel) for rel in names if (Path(root) / rel).is_file()}


def set_append_only(path: Path) -> bool:
    path = Path(path)
    path.touch(exist_ok=True)
    if not hasattr(os, "chflags"):
        return False
    os.chflags(path, os.stat(path).st_flags | UF_APPEND)
    return bool(os.stat(path).st_flags & UF_APPEND)


def clear_append_only(path: Path) -> None:
    path = Path(path)
    if path.exists() and hasattr(os, "chflags"):
        os.chflags(path, os.stat(path).st_flags & ~UF_APPEND)


def remove_tree(path: Path) -> None:
    """rmtree that first clears the append-only flag a crashed run may have left behind."""
    path = Path(path)
    if not path.exists():
        return
    if hasattr(os, "chflags"):
        for p in [path, *path.rglob("*")]:
            try:
                st = os.lstat(p)
                if st.st_flags & UF_APPEND:
                    os.chflags(p, st.st_flags & ~UF_APPEND, follow_symlinks=False)
            except OSError:
                pass
    shutil.rmtree(path)


# -- files the run made, read by the harness without following links (R1 re-check 2, finding 4) -----------------
def regular_file(path: Path) -> bool:
    """A regular file, not a link to one (lstat), so the harness never reads through a link the run made."""
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def real_dir(path: Path) -> bool:
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def read_regular(path: Path, limit: int = 1 << 20) -> bytes | None:
    """The bytes of path if it is a regular file of at most `limit` bytes; None for a link, a FIFO, a device, a
    folder, a missing or a larger file. O_NOFOLLOW and O_NONBLOCK: a link is refused and a FIFO cannot block."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > limit:
            return None
        chunks, left = [], limit + 1
        while left > 0:
            b = os.read(fd, min(left, 1 << 20))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
        return None if len(data) > limit else data
    finally:
        os.close(fd)


def unusual_entries(root: Path) -> list[dict]:
    """Links and special files (FIFOs, sockets, devices) under root, without following any link: what a run left
    that is not a plain file or folder. Recorded in the manifest; the harness copies and hashes plain files only."""
    root = Path(root)
    out = []
    if not real_dir(root):
        return out
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in [*dirnames, *filenames]:
            p = Path(dirpath) / name
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISLNK(st.st_mode):
                try:
                    target = os.readlink(p)
                except OSError:
                    target = None
                out.append({"path": str(p.relative_to(root)), "kind": "link", "target": target})
            elif not (stat.S_ISREG(st.st_mode) or stat.S_ISDIR(st.st_mode)):
                out.append({"path": str(p.relative_to(root)), "kind": "special"})
    return sorted(out, key=lambda e: e["path"])


def copy_tree_plain(src: Path, dst: Path) -> None:
    """copytree that keeps links as links (never follows them) and leaves special files out (shutil would fail on
    a FIFO, or block reading it)."""
    def copy(s, d):
        if regular_file(s):
            shutil.copy2(s, d, follow_symlinks=False)

    shutil.copytree(src, dst, symlinks=True, copy_function=copy)
