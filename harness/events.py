"""The run's event log: one JSON object per line, appended by the worker, the LAMMPS guard and the hook loop.

The parent process (run_task) builds the manifest from this file, so the manifest is complete even when the
agent is killed by the task timeout.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


class EventLog:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def write(self, kind: str, /, **data) -> dict:
        event = {"type": kind, "time": round(time.time(), 3), **data}
        # A newline first as well as last (R1 re-check 2, finding 6): a line someone left without its newline ends
        # there, instead of swallowing this event. Blank lines are skipped when reading.
        line = "\n" + json.dumps(event, default=str) + "\n"
        # one write call with O_APPEND: lines from different processes do not interleave
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
        return event

    def read(self) -> list[dict]:
        return self.read_counted()[0]

    def read_counted(self) -> tuple[list[dict], int]:
        """The events, and how many non-blank lines are not a JSON object (a line cut short by a kill, or one
        written by something other than the harness's writers). The manifest records the count."""
        if not self.path.exists():
            return [], 0
        out, bad = [], 0
        for line in self.path.read_text(errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                bad += 1
                continue
            if isinstance(obj, dict):
                out.append(obj)
            else:
                bad += 1
        return out, bad

    def count(self, kind: str) -> int:
        return sum(1 for e in self.read() if e.get("type") == kind)


# -- the worker's report to run_task (R1 re-check 2, finding 4; R1 re-check 3, finding 2) -----------------------------
# The worker reports its status and the hook's statement to run_task, never in files the run could change. Since
# R1 re-check 3 the channel is a Unix socket that run_task listens on: the worker connects once per message, and
# run_task asks the kernel which process connected (LOCAL_PEERPID). Only messages from the worker process itself
# are kept. A process forked from the worker (which kept the old pipe), a LAMMPS `shell` line or anything else in the
# run can connect too, but what it sends is counted as rejected and never used, whenever it sends it. Since R1
# re-check 4 (finding A) such a connection is closed unread, and none can hold run_task (ResultServer).
RESULT_SOCKET_VAR = "MDDR_RESULT_SOCKET"
_result_path: str | None = None
SOL_LOCAL, LOCAL_PEERPID = 0, 0x002          # <sys/un.h>: the pid of the process that connected


def open_result_channel() -> bool:
    """In the worker: take the socket path run_task gave (and drop it from the environment its children get)."""
    global _result_path
    _result_path = os.environ.pop(RESULT_SOCKET_VAR, None)
    return bool(_result_path)


def send_result(kind: str, **payload) -> None:
    """One JSON message on its own connection: {"kind": "result" | "diagnosis", ...}. A refused connection (the
    listen queue full) is tried again for up to 30 s."""
    if not _result_path:
        return
    import socket

    data = (json.dumps({"kind": kind, **payload}, default=str) + "\n").encode()
    end = time.time() + 30
    while True:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(60)
        try:
            s.connect(_result_path)
        except (ConnectionRefusedError, BlockingIOError):
            s.close()
            if time.time() > end:
                raise
            time.sleep(0.2)
            continue
        break
    try:
        s.sendall(data)
        s.recv(1)          # run_task's acknowledgement: the connection stays open until it has read who sent this
    finally:
        s.close()


class ResultServer:
    """In run_task: listens on the socket on a thread, and keeps the messages the worker process itself sent.

    Since R1 re-check 4 (finding A) no connection can hold run_task:
    - the sender's pid is asked first, and a connection from any other process is closed at once, unread (counted
      in rejected());
    - a connection from the worker gets 10 s in all (not per read); messages over 4 MB are dropped;
    - stop() lets the thread read what is already waiting for at most 5 s, joins it with a time limit, and closes.
    The server is made before the worker starts (so the socket exists) and started with the worker's pid."""

    MESSAGE_LIMIT = 4 << 20
    CONNECTION_S, DRAIN_S, JOIN_S = 10.0, 5.0, 10.0

    def __init__(self, path: Path):
        import socket
        import threading

        self.path = str(path)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        os.chmod(self.path, 0o600)
        self.sock.listen(128)
        self.worker_pid: int | None = None
        self.messages: list[tuple[int, dict]] = []
        self.dropped = 0
        self.rejected_connections = 0
        self.connections = 0
        self.stop_timed_out = False
        self._stop = threading.Event()
        self._hard_end: float | None = None        # set by stop(): nothing is read after it
        self._final: tuple[list[tuple[int, dict]], int] | None = None
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def start(self, worker_pid: int) -> "ResultServer":
        self.worker_pid = int(worker_pid)
        self._thread.start()
        return self

    def _serve_one(self, conn) -> None:
        import struct

        self.connections += 1
        deadline = time.monotonic() + self.CONNECTION_S
        chunks = []
        try:
            # who connected, asked while the sender waits for the acknowledgement (the kernel answers only while
            # the connection is open)
            conn.settimeout(1.0)
            pid = struct.unpack("i", conn.getsockopt(SOL_LOCAL, LOCAL_PEERPID, 4))[0]
            if pid != self.worker_pid:
                self.rejected_connections += 1          # closed unread
                return
            size = 0
            while True:
                end = deadline if self._hard_end is None else min(deadline, self._hard_end)
                left = end - time.monotonic()
                if left <= 0:
                    self.dropped += 1
                    return
                conn.settimeout(left)
                b = conn.recv(1 << 16)
                if not b:
                    break
                size += len(b)
                if size > self.MESSAGE_LIMIT:
                    self.dropped += 1
                    return
                chunks.append(b)
                if b.endswith(b"\n"):
                    break
            conn.settimeout(1.0)
            conn.sendall(b"k")
        except OSError:
            self.dropped += 1
            return
        finally:
            conn.close()
        for line in b"".join(chunks).splitlines():
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError):
                self.dropped += 1
                continue
            if isinstance(msg, dict) and isinstance(msg.get("kind"), str):
                self.messages.append((pid, msg))
            else:
                self.dropped += 1

    def _accept_pending(self, timeout: float) -> bool:
        import select

        try:
            ready, _, _ = select.select([self.sock], [], [], timeout)
        except (OSError, ValueError):
            return False
        if not ready:
            return False
        try:
            conn, _ = self.sock.accept()
        except OSError:
            return False
        self._serve_one(conn)
        return True

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._accept_pending(0.2)
        while self._hard_end is not None and time.monotonic() < self._hard_end and self._accept_pending(0.0):
            pass

    def stop(self) -> None:
        """After the worker has exited: read what is already waiting (at most DRAIN_S), then close. Returns within
        about DRAIN_S + 0.2 s whatever any connection does; JOIN_S is a last limit."""
        if self._stop.is_set():
            return
        self._hard_end = time.monotonic() + self.DRAIN_S
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=self.DRAIN_S + self.JOIN_S)
            self.stop_timed_out = self._thread.is_alive()
        try:
            self.sock.close()
        except OSError:
            pass
        try:
            os.unlink(self.path)
        except OSError:
            pass
        # what was read by now; nothing the thread might still read after this is used
        self._final = (list(self.messages), self.rejected_connections)

    def _read(self) -> tuple[list[tuple[int, dict]], int]:
        return self._final if self._final is not None else (self.messages, self.rejected_connections)

    def from_pid(self, pid: int, kind: str) -> list[dict]:
        return [m for p, m in self._read()[0] if p == pid and m.get("kind") == kind]

    def rejected(self, pid: int) -> int:
        """Connections from any process but the worker (closed unread), and any message not from pid."""
        messages, refused = self._read()
        return refused + sum(1 for p, _ in messages if p != pid)
