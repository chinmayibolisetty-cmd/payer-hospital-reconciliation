"""Tests for the disk guard's pause/resume rule."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ingest"))
import disk_guard as dg  # noqa: E402


def test_pause_below_one_gb_and_resume_only_above_margin() -> None:
    assert dg.next_state(False, int(0.9e9)) is True
    assert dg.next_state(True, int(1.1e9)) is True  # inside the margin: stay paused
    assert dg.next_state(True, int(1.3e9)) is False
    assert dg.next_state(False, int(1.1e9)) is False
