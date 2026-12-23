import shutil
import sys
from pathlib import Path

import pytest

A2S_SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)
sys.path.insert(0, str(A2S_SCRIPTS_DIR))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    fake_home = tmp_path / 'home'
    fake_home.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setattr(shutil, 'which', lambda _name: None)
    return fake_home
