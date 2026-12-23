from pathlib import Path

from anything_to_skill.core.models import RunSummary
from anything_to_skill.core.workspace import Ctx
from anything_to_skill.sources.local import convert as convert_module, run as run_module
from anything_to_skill.sources.local.walk import walk

from scripts.tests import a2s_local_support
from scripts.tests.a2s_local_support import (
    DOCS,
    PASSTHROUGH_DONE,
    TWO,
    _args,
    _files,
    _seed,
)

ctx = a2s_local_support.ctx


SKIPPED = 2  # empty.txt, binary.txt


def _rel(paths: list[Path]) -> list[str]:
    return [p.relative_to(DOCS.resolve()).as_posix() for p in paths]


class TestWalk:
    def test_ignores_hidden_binary_and_dependency_dirs(self) -> None:
        assert _rel(walk(DOCS)) == [
            'README.md',
            'binary.txt',
            'book.pdf',
            'empty.txt',
            'guide/config.rst',
            'guide/setup.md',
            'notes.txt',
        ]

    def test_single_file(self) -> None:
        assert walk(DOCS / 'notes.txt') == [(DOCS / 'notes.txt').resolve()]
        assert walk(DOCS / 'data.json') == []

    def test_missing_path(self, tmp_path: Path) -> None:
        assert walk(tmp_path / 'nope') == []

    def test_symlinks_are_not_followed(self, tmp_path: Path) -> None:
        outside = tmp_path / 'outside'
        outside.mkdir()
        (outside / 'secret.md').write_text('secret')
        root = tmp_path / 'root'
        root.mkdir()
        (root / 'ok.md').write_text('ok')
        (root / 'link.md').symlink_to(outside / 'secret.md')
        (root / 'linkdir').symlink_to(outside, target_is_directory=True)
        assert _rel_to(walk(root), root) == ['ok.md']


def _rel_to(paths: list[Path], root: Path) -> list[str]:
    return [p.relative_to(root.resolve()).as_posix() for p in paths]


class TestOutline:
    def test_skips_fenced_code_and_deep_headings(self) -> None:
        md = '# A\n```\n# not\n```\n## B\n### C\n#Nope\n'
        assert convert_module.outline(md) == ['A', 'B']
        assert convert_module.outline(md, max_level=3) == ['A', 'B', 'C']

    def test_limit(self) -> None:
        assert convert_module.outline('# a\n# b\n# c\n', limit=2) == ['a', 'b']


class TestPassthrough:
    def test_folder_seed_expands_and_ingests(self, ctx: Ctx) -> None:
        seed = _seed(ctx, DOCS)
        summary = run_module.run(ctx, _args())
        assert (summary.done, summary.skipped, summary.needs_convert) == (
            PASSTHROUGH_DONE,
            SKIPPED,
            1,
        )
        assert summary.failed == 0
        assert ctx.store.get(seed).status == 'skipped'

        files = _files(ctx)
        readme = files['README.md']
        assert readme.status == 'done'
        assert readme.title == 'Handbook'
        assert readme.hint == {
            'path': 'README.md',
            'headings': ['Handbook', 'Install', 'Usage'],
        }
        assert readme.depth == 0
        assert '```sh' in ctx.store.read_markdown(readme.id)

        setup = files['setup.md']
        assert setup.hint['path'] == 'guide/setup.md'
        assert setup.depth == 1
        assert files['config.rst'].title == 'config'
        assert files['book.pdf'].status == 'needs_convert'
        assert files['empty.txt'].status == files['binary.txt'].status == 'skipped'
        assert files['binary.txt'].error == 'binary content'
        assert ctx.store.token_total('local') > 0

    def test_rerun_is_a_noop(self, ctx: Ctx) -> None:
        _seed(ctx, DOCS)
        run_module.run(ctx, _args())
        again = run_module.run(ctx, _args())
        assert (again.done, again.skipped, again.failed) == (0, 0, 0)
        assert again.needs_convert == 1

    def test_single_file_seed_does_not_collide_with_its_unit(self, ctx: Ctx) -> None:
        _seed(ctx, DOCS / 'notes.txt')
        summary = run_module.run(ctx, _args())
        assert summary.done == 1
        (unit,) = ctx.store.units('local', kind='file')
        assert unit.hint['path'] == 'notes.txt'
        assert ctx.store.read_markdown(unit.id) == 'plain notes\n'

    def test_file_that_became_a_symlink_is_skipped(
        self, ctx: Ctx, tmp_path: Path
    ) -> None:
        folder = tmp_path / 'docs'
        folder.mkdir()
        target = folder / 'a.md'
        target.write_text('# A\n\nbody\n')
        outside = tmp_path / 'secret.md'
        outside.write_text('# Secret\n')
        _seed(ctx, folder)
        run_module._expand(ctx, ctx.store.claim('local')[0], RunSummary())  # noqa: SLF001
        target.unlink()
        target.symlink_to(outside)
        summary = run_module.run(ctx, _args())
        assert (summary.done, summary.skipped) == (0, 1)
        assert not list((ctx.store.root / 'md').glob('*.md'))

    def test_seed_without_supported_files_is_skipped(
        self, ctx: Ctx, tmp_path: Path
    ) -> None:
        empty = tmp_path / 'empty'
        empty.mkdir()
        seed = _seed(ctx, empty)
        summary = run_module.run(ctx, _args())
        assert summary.skipped == 1
        assert 'no supported files' in summary.errors[0]
        assert ctx.store.get(seed).status == 'skipped'

    def test_max_pages_caps_file_units(self, ctx: Ctx) -> None:
        _seed(ctx, DOCS)
        ctx.max_pages = TWO
        summary = run_module.run(ctx, _args())
        assert summary.done + summary.skipped + summary.needs_convert == TWO

    def test_invisible_unicode_is_stripped(self, ctx: Ctx, tmp_path: Path) -> None:
        note = tmp_path / 'a.md'
        note.write_text('# Title\n\nhi\u200b there\U000e0041\n')
        _seed(ctx, note)
        run_module.run(ctx, _args())
        (unit,) = ctx.store.units('local', kind='file')
        assert ctx.store.read_markdown(unit.id) == '# Title\n\nhi there\n'

    def test_unreadable_file_fails_without_crashing(
        self, ctx: Ctx, tmp_path: Path
    ) -> None:
        note = tmp_path / 'gone.md'
        note.write_text('# x')
        _seed(ctx, note)
        ctx.store.add_unit(
            'local',
            'file:///nowhere/lost.md',
            kind='file',
            meta={'path': str(tmp_path / 'lost.md')},
        )
        summary = run_module.run(ctx, _args())
        assert (summary.done, summary.failed) == (1, 1)
        assert 'lost.md' in summary.errors[0]
