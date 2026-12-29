"""Pause running processes while free disk space is low, and resume them when it recovers.

For a run started before ingest/tic_extract.py had its own disk check: sends SIGSTOP to the
given processes (and their children) when free space falls below 1 GB, and SIGCONT once it is
back above 1.2 GB (a margin, so it does not flap). Exits when the processes are gone.

Usage:
  python ingest/disk_guard.py <pid> [<pid> ...]
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAUSE_BELOW = 1_000_000_000
RESUME_ABOVE = 1_200_000_000
POLL_SECONDS = 30


def family(pids: list[int]) -> list[int]:
    """The given processes and all their descendants that are still alive."""
    found, queue = [], list(pids)
    while queue:
        pid = queue.pop()
        if pid in found or not alive(pid):
            continue
        found.append(pid)
        children = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout.split()
        queue += [int(c) for c in children]
    return found


def alive(pid: int) -> bool:
    """True if the process exists."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def next_state(paused: bool, free: int) -> bool:
    """Paused or not, given the current state and free bytes (hysteresis between the two limits)."""
    if not paused and free < PAUSE_BELOW:
        return True
    if paused and free > RESUME_ABOVE:
        return False
    return paused


def main(pids: list[int]) -> None:
    """Watch free space until the processes exit."""
    paused = False
    while family(pids):
        free = shutil.disk_usage(ROOT).free
        state = next_state(paused, free)
        if state != paused:
            sig = signal.SIGSTOP if state else signal.SIGCONT
            for pid in family(pids):
                os.kill(pid, sig)
            print(f"{time.strftime('%H:%M:%S')} {'paused' if state else 'resumed'} at {free / 1e9:.2f} GB free", flush=True)
            paused = state
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main([int(p) for p in sys.argv[1:]])
