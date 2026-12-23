import importlib.util
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from anything_to_skill import cli
from anything_to_skill.core.models import RunSummary
from anything_to_skill.core.workspace import Ctx, Workspace
from anything_to_skill.sources.local import convert as convert_module, run as run_module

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


PDF = DOCS / 'book.pdf'


MAX_ATTEMPTS = 4


class TestConvertPhase:
    def test_converts_needs_convert_units_with_stub(
        self, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: list[str] = []

        def fake(path: Path) -> tuple[str, str | None]:
            seen.append(path.name)
            return '# Book Title\n\nbody\n\n## Chapter 1\n\ntext\n', 'Book Title'

        monkeypatch.setattr(run_module, 'convert', fake)
        _seed(ctx, PDF)
        summary = run_module.run(ctx, _args())
        assert summary.needs_convert == 1
        assert seen == []

        summary = run_module.run(ctx, _args(convert=True))
        assert seen == ['book.pdf']
        assert (summary.done, summary.needs_convert) == (1, 0)
        (unit,) = ctx.store.units('local', kind='file')
        assert unit.status == 'done'
        assert unit.title == 'Book Title'
        assert unit.hint['headings'] == ['Book Title', 'Chapter 1']

    def test_single_run_with_convert_flag_does_both_phases(
        self, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(run_module, 'convert', lambda _p: ('# T\n\nbody\n', 'T'))
        _seed(ctx, DOCS)
        summary = run_module.run(ctx, _args(convert=True))
        assert summary.done == PASSTHROUGH_DONE + 1
        assert summary.needs_convert == 0
        assert _files(ctx)['book.pdf'].title == 'T'

    def test_failed_conversion_stays_queued_for_retry(
        self, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(_path: Path) -> tuple[str, str | None]:
            raise convert_module.ConversionError('standard: broken')

        monkeypatch.setattr(run_module, 'convert', boom)
        _seed(ctx, PDF)
        summary = run_module.run(ctx, _args(convert=True))
        assert (summary.done, summary.failed, summary.needs_convert) == (0, 0, 1)
        assert 'broken' in summary.errors[0]
        (unit,) = ctx.store.units('local', kind='file')
        assert unit.status == 'needs_convert'
        assert unit.error == 'standard: broken'
        assert unit.next_at > 0

    def test_exhausted_attempts_mark_failed(
        self, ctx: Ctx, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def boom(_path: Path) -> tuple[str, str | None]:
            raise convert_module.ConversionError('nope')

        monkeypatch.setattr(run_module, 'convert', boom)
        _seed(ctx, PDF)
        summary = RunSummary()
        for _ in range(MAX_ATTEMPTS):
            summary = run_module.run(ctx, _args(convert=True))
            ctx.store._run('UPDATE unit SET next_at = 0')  # noqa: SLF001
        assert (summary.failed, summary.needs_convert) == (1, 0)
        assert ctx.store.units('local', kind='file')[0].status == 'failed'


class FakeConverter:
    def __init__(self, outcome: str | Exception) -> None:
        self.outcome = outcome

    def convert(self, _path: str) -> SimpleNamespace:
        if isinstance(self.outcome, Exception):
            raise self.outcome
        text = self.outcome
        return SimpleNamespace(document=SimpleNamespace(export_to_markdown=lambda: text))


def _fake_docling(
    monkeypatch: pytest.MonkeyPatch, outcomes: dict[str, str | Exception]
) -> list[str]:
    calls: list[str] = []

    def factory(step: str, image: bool) -> FakeConverter:  # noqa: ARG001
        calls.append(step)
        return FakeConverter(outcomes[step])

    monkeypatch.setattr(convert_module, '_docling', factory)
    return calls


class TestConvertChain:
    def test_first_good_step_wins(self, monkeypatch: pytest.MonkeyPatch) -> None:
        calls = _fake_docling(monkeypatch, {'standard': '# Real Title\n\n' + 'x' * 40})
        markdown, title = convert_module.convert(PDF)
        assert calls == ['standard']
        assert title == 'Real Title'
        assert markdown.startswith('# Real')

    def test_thin_output_and_errors_escalate(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _fake_docling(
            monkeypatch,
            {
                'standard': '<!-- image -->\n<!-- image -->',
                'accurate': RuntimeError('oom'),
                'ocr': 'scanned text ' * 5,
            },
        )
        markdown, title = convert_module.convert(PDF)
        assert calls == ['standard', 'accurate', 'ocr']
        assert markdown.startswith('scanned text')
        assert title is None

    def test_all_steps_fail_reports_every_reason(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_docling(
            monkeypatch,
            {
                'standard': RuntimeError('a'),
                'accurate': RuntimeError('b'),
                'ocr': RuntimeError('c'),
                'pypdfium2': '',
            },
        )
        monkeypatch.setattr(
            convert_module,
            '_pdftotext',
            lambda _p: (_ for _ in ()).throw(RuntimeError('pdftotext is not installed')),
        )
        with pytest.raises(convert_module.ConversionError) as err:
            convert_module.convert(PDF)
        message = str(err.value)
        for part in (
            'standard: RuntimeError: a',
            'ocr: RuntimeError: c',
            'pypdfium2: no text',
            'pdftotext',
        ):
            assert part in message

    def test_missing_docling_goes_straight_to_pdftotext(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: list[str] = []

        def no_docling(step: str, image: bool) -> None:  # noqa: ARG001
            seen.append(step)
            raise ModuleNotFoundError("No module named 'docling'", name='docling')

        monkeypatch.setattr(convert_module, '_docling', no_docling)
        monkeypatch.setattr(convert_module, '_pdftotext', lambda _p: 'layout text ' * 4)
        markdown, _title = convert_module.convert(PDF)
        assert seen == ['standard']
        assert markdown.startswith('layout text')

    def test_non_pdf_uses_only_the_default_converter(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        calls = _fake_docling(monkeypatch, {'default': '# Deck\n\n' + 'slide ' * 10})
        assert convert_module.convert(tmp_path / 'deck.pptx')[1] == 'Deck'
        assert calls == ['default']

    def test_images_only_try_ocr(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        calls = _fake_docling(monkeypatch, {'ocr': RuntimeError('no engine')})
        with pytest.raises(convert_module.ConversionError, match='no engine'):
            convert_module.convert(tmp_path / 'scan.png')
        assert calls == ['ocr']


class TestShimEntryPoints:
    def test_run_source_ingests_and_prints_the_summary(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ws = Workspace.create('t', tmp_path / '.cc-arsenal' / 'a2s')
        with ws.open_store() as store:
            store.add_unit('local', str(DOCS.resolve()), kind='seed', priority=100)
        argv = ['--slug', 't', '--base', str(ws.dir.parent), '--max-pages', '2']
        assert cli.run_source('local', argv) == 0
        # --max-pages 2: seed plus one file.
        assert json.loads(capsys.readouterr().out)['done'] == 1

    def test_run_source_without_a_workspace_exits_2(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli.run_source('local', ['--slug', 'nope', '--base', str(tmp_path)]) == TWO
        assert capsys.readouterr().err.startswith('ingest-local:')

    def test_run_command_reports_a_missing_workspace_and_passes_the_rest(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        ran = []
        assert (
            cli.run_command(
                'judge',
                ['--slug', 'nope', '--base', str(tmp_path)],
                lambda _p: None,
                lambda _ws, _a: ran.append(1) or 0,
            )
            == TWO
        )
        assert capsys.readouterr().err.startswith('judge:')
        assert not ran


@pytest.mark.skipif(shutil.which('pdftotext') is None, reason='pdftotext not installed')
def test_pdftotext_fallback_on_real_pdf() -> None:
    assert 'Hello from the fixture PDF' in convert_module._pdftotext(PDF)  # noqa: SLF001


@pytest.mark.skipif(
    importlib.util.find_spec('docling') is None or not os.environ.get('A2S_LIVE'),
    reason='needs docling and its model downloads; set A2S_LIVE=1 to run',
)
def test_real_docling_conversion() -> None:
    markdown, _title = convert_module.convert(PDF)
    assert 'Hello from the fixture PDF' in markdown
