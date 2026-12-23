import subprocess
import sys
from pathlib import Path

import pytest
from anything_to_skill import sources
from anything_to_skill.core.store import USER_DROPS_KEY
from anything_to_skill.core.workspace import Ctx, Workspace, WorkspaceError

from scripts.tests.a2s_core_support import THREE

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


def test_workspace_layout_and_slug_validation(tmp_path: Path) -> None:
    ws = Workspace.create('pg-docs', tmp_path)
    assert ws.dir == tmp_path / 'pg-docs'
    assert ws.authored_dir.is_dir()
    assert ws.plan_path.name == 'plan.json'
    for bad in ('../x', 'A B', '', '-x'):
        with pytest.raises(WorkspaceError):
            Workspace.create(bad, tmp_path)


def test_workspace_find_requires_slug_when_ambiguous(tmp_path: Path) -> None:
    with pytest.raises(WorkspaceError, match='no workspace'):
        Workspace.find(None, tmp_path)
    for slug in ('a', 'b'):
        Workspace.create(slug, tmp_path).open_store().close()
    with pytest.raises(WorkspaceError, match='--slug'):
        Workspace.find(None, tmp_path)
    assert Workspace.find('b', tmp_path).slug == 'b'


def test_ctx_reads_goal_effort_and_budget(tmp_path: Path) -> None:
    ws = Workspace.create('w', tmp_path)
    with ws.open_store() as s:
        s.set_meta('goal', 'indexes')
        s.set_meta('effort', 'quick')
        ctx = Ctx.open(ws, s, max_pages=THREE)
        assert (ctx.goal, ctx.effort, ctx.max_pages) == ('indexes', 'quick', THREE)
        assert ctx.token_budget == 50_000  # noqa: PLR2004
        assert not ctx.over_budget()
        s.finish(s.add_unit('web', 'https://x.test/a'), 'x' * 200_000)
        assert ctx.over_budget()
        s.set_meta(USER_DROPS_KEY, {'1': 'x'})
        assert not ctx.over_budget()
        s.set_meta(USER_DROPS_KEY, {})
        ctx.effort = 'complete'
        assert not ctx.over_budget()


@pytest.mark.parametrize(
    ('arg', 'expected'),
    [
        ('https://www.youtube.com/watch?v=abc', ('youtube', 10)),
        ('https://youtu.be/abc', ('youtube', 10)),
        ('https://docs.example.com/guide/', ('web', 1)),
        ('http://example.com', ('web', 1)),
        ('a topic to research', None),
        ('ftp://example.com/x', None),
    ],
)
def test_route_urls_and_topics(arg: str, expected: tuple[str, int] | None) -> None:
    assert sources.route(arg) == expected


def test_route_local_paths_win_over_web(tmp_path: Path) -> None:
    (tmp_path / 'book.pdf').write_bytes(b'%PDF')
    assert sources.route(str(tmp_path)) == ('local', 10)
    assert sources.route(str(tmp_path / 'book.pdf')) == ('local', 10)
    assert sources.route(str(tmp_path / 'missing.pdf')) is None


def test_unknown_source_name_is_rejected() -> None:
    with pytest.raises(ValueError, match='unknown source'):
        sources.load_run('gopher')


def test_routing_imports_no_run_modules_or_heavy_deps() -> None:
    probe = (
        'import sys; sys.path.insert(0, sys.argv[1]);'
        'from anything_to_skill import sources; sources.route("https://example.com");'
        'bad = [m for m in sys.modules if m.endswith(".run") or m.split(".")[0] in '
        '("curl_cffi", "docling", "yt_dlp", "laya", "trafilatura")];'
        'print(bad); sys.exit(1 if bad else 0)'
    )
    done = subprocess.run(
        [sys.executable, '-c', probe, str(SCRIPTS_DIR)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout
