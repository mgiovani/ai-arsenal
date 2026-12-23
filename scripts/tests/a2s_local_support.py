import argparse
from collections.abc import Iterator
from pathlib import Path

import pytest
from anything_to_skill.core.models import Unit
from anything_to_skill.core.workspace import Ctx, Workspace

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


DOCS = Path(__file__).parent / 'fixtures' / 'anything_to_skill' / 'local' / 'docs'


PASSTHROUGH_DONE = 4  # README.md, guide/setup.md, guide/config.rst, notes.txt


TWO = 2


def _args(*, convert: bool = False) -> argparse.Namespace:
    return argparse.Namespace(convert=convert)


@pytest.fixture
def ctx(tmp_path: Path) -> Iterator[Ctx]:
    ws = Workspace.create('t', tmp_path / '.cc-arsenal' / 'a2s')
    with ws.open_store() as store:
        yield Ctx.open(ws, store)


def _seed(ctx: Ctx, path: Path) -> int:
    return ctx.store.add_unit('local', str(path.resolve()), kind='seed', priority=100)


def _files(ctx: Ctx) -> dict[str, Unit]:
    return {Path(u.meta['path']).name: u for u in ctx.store.units('local', kind='file')}
