# ruff: noqa: PLR2004, SLF001, PTH115, PTH118
import argparse
import importlib.util
import os
from pathlib import Path

import pytest
from anything_to_skill import cli
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.emit import templates
from anything_to_skill.emit.link import link_skill
from anything_to_skill.sources.local import run as local_run

from scripts.tests import a2s_emit_scan_support
from scripts.tests.a2s_emit_scan_support import PAGE_A, PAGE_B

ws = a2s_emit_scan_support.ws


SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


def test_quick_validate_route_regex_ignores_the_sentence_period(tmp_path: Path) -> None:
    path = SCRIPTS_DIR.parents[1] / 'create-skill' / 'scripts' / 'quick_validate.py'
    spec = importlib.util.spec_from_file_location('qv_under_test', path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    (tmp_path / 'references').mkdir()
    (tmp_path / 'references' / 'best-practices.md').write_text('x')
    check = module._validate_internal_references
    assert check(tmp_path, 'Read references/best-practices.md.') == []
    assert check(tmp_path, 'See references/gone.md.') == [
        'Referenced file not found: references/gone.md'
    ]


class TestTemplatesAndLink:
    def test_render_substitutes_and_requires_all_values(self) -> None:
        text = templates.render('SKILL.md.tmpl', name='n', description='d', body='b')
        assert text.startswith('---\nname: n\ndescription: d\n---')
        with pytest.raises(KeyError):
            templates.render('SKILL.md.tmpl', name='n')

    def test_link_is_relative_and_idempotent(self, tmp_path: Path) -> None:
        target = tmp_path / '.agents' / 'skills' / 'foo'
        target.mkdir(parents=True)
        link = tmp_path / '.claude' / 'skills' / 'foo'
        assert link_skill(target, link) == link
        assert os.readlink(link) == os.path.join('..', '..', '.agents', 'skills', 'foo')
        assert link.resolve() == target.resolve()
        link_skill(target, link)

    def test_link_refuses_to_clobber(self, tmp_path: Path) -> None:
        target = tmp_path / 'a'
        target.mkdir()
        (tmp_path / 'other').mkdir()
        real = tmp_path / 'l1'
        real.mkdir()
        with pytest.raises(FileExistsError):
            link_skill(target, real)
        (tmp_path / 'l2').symlink_to('other')
        with pytest.raises(FileExistsError):
            link_skill(target, tmp_path / 'l2')
        (tmp_path / 'l3').symlink_to('missing')
        with pytest.raises(FileExistsError):
            link_skill(target, tmp_path / 'l3')
        assert real.is_dir()
        assert os.readlink(tmp_path / 'l2') == 'other'


class TestPipeline:
    def test_local_folder_goes_from_seed_to_verified_skill(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        monkeypatch.chdir(tmp_path)
        docs = tmp_path / 'notes'
        for folder, body in (('guide', PAGE_A), ('ops', PAGE_B)):
            (docs / folder).mkdir(parents=True)
            for i in range(3):
                (docs / folder / f'p{i}.md').write_text(f'{body}\nPage {folder}{i}.\n')
        base = str(tmp_path / '.cc-arsenal' / 'a2s')
        out = str(tmp_path / 'out' / 'notes-skill')
        assert (
            cli.main(['init', 'n', '--base', base, '--goal', 'notes', '--out', out]) == 0
        )
        assert cli.main(['seed', '--slug', 'n', '--base', base, str(docs)]) == 0
        ws = Workspace.find('n', tmp_path / '.cc-arsenal' / 'a2s')
        with ws.open_store() as st:
            summary = local_run.run(Ctx.open(ws, st), argparse.Namespace(convert=False))
        assert summary.done == 6
        for command in ('plan', 'brief'):
            assert cli.main([command, '--slug', 'n', '--base', base]) == 0
        capsys.readouterr()
        assert cli.main(['emit', '--slug', 'n', '--base', base]) == 0
        assert cli.main(['verify', '--slug', 'n', '--base', base]) == 0
        emitted = '\n'.join(p.read_text() for p in Path(out).rglob('*.md'))
        assert str(tmp_path) not in emitted
        assert 'Source: guide/p0.md' in emitted
