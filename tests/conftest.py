"""Shared fixtures: isolate settings under a temp APPDATA and put app/ on sys.path."""
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))


@pytest.fixture()
def isolated_home(monkeypatch, tmp_path):
    monkeypatch.setenv("APPDATA", str(tmp_path / "AppData"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.delenv("TERNDECK_DEMO", raising=False)
    (tmp_path / "AppData").mkdir(parents=True, exist_ok=True)
    return tmp_path
