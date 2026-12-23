# ruff: noqa: PLR2004, SLF001, ARG005
import json
import os
import shutil
from pathlib import Path

import pytest
from anything_to_skill import cli
from anything_to_skill.compact import (
    gate,
    layout,
    swap,
    verify,
)
from anything_to_skill.core.workspace import Workspace

from scripts.tests import a2s_compact_support
from scripts.tests.a2s_compact_support import (
    COMPACT_HUB,
    EVALS,
    cli_run,
    skill,
    stage,
)

ws = a2s_compact_support.ws


class TestFreeze:
    def test_first_brief_freezes_and_copies_evals_verbatim(self, ws: Workspace) -> None:
        emitted = skill(ws) / 'evals' / 'evals.json'
        assert cli_run(ws, 'compact-brief') == 0
        assert ws.evals_frozen_path.read_text() == emitted.read_text()
        assert (
            ws.compact_dir / 'evals' / 'evals.json'
        ).read_text() == emitted.read_text()
        assert (ws.compact_dir / 'evals' / 'trigger-eval.json').is_file()
        assert 'never edit' in ws.compact_brief_path.read_text('utf-8')

    def test_brief_restores_evals_the_compactor_touched(self, ws: Workspace) -> None:
        assert cli_run(ws, 'compact-brief') == 0
        (ws.compact_dir / 'evals' / 'evals.json').write_text('{"evals": []}')
        assert cli_run(ws, 'compact-brief') == 0
        assert json.loads((ws.compact_dir / 'evals' / 'evals.json').read_text()) == EVALS

    def test_freeze_is_kept_until_forced(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert cli_run(ws, 'evals-freeze') == 0
        stronger = {**EVALS, 'evals': [{**EVALS['evals'][0], 'id': 'stronger'}]}
        (skill(ws) / 'evals' / 'evals.json').write_text(json.dumps(stronger))
        capsys.readouterr()
        assert cli_run(ws, 'evals-freeze') == 0
        assert 'kept the existing frozen set' in capsys.readouterr().err
        assert json.loads(ws.evals_frozen_path.read_text()) == EVALS
        assert cli_run(ws, 'compact-brief') == 0
        assert json.loads(ws.evals_frozen_path.read_text()) == EVALS
        assert cli_run(ws, 'evals-freeze', '--force') == 0
        assert json.loads(ws.evals_frozen_path.read_text()) == stronger
        assert (
            json.loads((ws.compact_dir / 'evals' / 'evals.json').read_text()) == stronger
        )

    def test_freeze_writes_prompts_without_assertions(self, ws: Workspace) -> None:
        assert cli_run(ws, 'evals-freeze') == 0
        prompts = json.loads(ws.eval_prompts_path.read_text())
        assert prompts == {
            'evals': [{'id': c['id'], 'prompt': c['prompt']} for c in EVALS['evals']]
        }
        assert 'assertions' not in ws.eval_prompts_path.read_text()

    def test_freeze_reads_the_backup_once_compacted(self, ws: Workspace) -> None:
        assert cli_run(ws, 'evals-freeze') == 0
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 0
        ws.evals_frozen_path.unlink()
        assert cli_run(ws, 'evals-freeze') == 0
        assert json.loads(ws.evals_frozen_path.read_text()) == EVALS

    def test_freeze_warns_on_file_read_assertions_and_rejects_bad_files(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        emitted = skill(ws) / 'evals' / 'evals.json'
        weak = {
            **EVALS,
            'evals': [{**EVALS['evals'][0], 'assertions': ['Reads references/INDEX.md']}],
        }
        emitted.write_text(json.dumps(weak))
        assert cli_run(ws, 'evals-freeze') == 0
        assert 'files or process' in capsys.readouterr().err
        emitted.write_text('{"evals": "nope"}')
        assert cli_run(ws, 'evals-freeze', '--force') == 2
        emitted.unlink()
        assert cli_run(ws, 'evals-freeze', '--force') == 0
        ws.evals_frozen_path.unlink()
        assert cli_run(ws, 'evals-freeze') == 2

    def test_emit_verify_warns_on_process_assertions(self, ws: Workspace) -> None:
        emitted = skill(ws) / 'evals' / 'evals.json'
        weak = {
            **EVALS,
            'evals': [
                {**EVALS['evals'][0], 'assertions': ['Reads references/INDEX.md first']}
            ],
        }
        emitted.write_text(json.dumps(weak))
        assert cli.main(['verify', '--slug', ws.slug, '--base', str(ws.dir.parent)]) == 0
        report = json.loads(ws.verify_path.read_text())
        assert {'eval-process-assertion'} == {
            f['rule'] for f in report['findings'] if f['file'] == 'evals/evals.json'
        }


class TestGate:
    @pytest.mark.parametrize(
        ('none', 'full', 'compact', 'decision'),
        [
            (0.3, 0.9, 0.9, 'accept'),
            (0.3, 0.9, 0.85, 'accept'),
            (0.3, 0.9, 0.8, 'reject-lost-too-much'),
            (0.3, 0.35, 0.35, 'reject-no-gain-over-none'),
            (0.5, 0.6, 0.55, 'reject-no-gain-over-none'),
            (0.5, 0.6, 0.6, 'accept'),
            (0.9, 1.0, 1.0, 'strengthen-evals'),
        ],
    )
    def test_decide(
        self, none: float, full: float, compact: float, decision: str
    ) -> None:
        assert gate.decide(none, full, compact)['decision'] == decision

    def test_cli_records_decision_lost_assertions_and_tokens(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        stage(ws)
        assert cli_run(ws, 'compact-verify') == 0
        args = ('compact-gate', '--none', '0.2', '--full', '0.8', '--compact', '0.8')
        assert cli_run(ws, *args, '--lost', 'sets fillfactor 90') == 0
        out = capsys.readouterr().out
        assert 'accept' in out
        assert 'lost: sets fillfactor 90' in out
        rec = json.loads(ws.compact_gate_path.read_text())
        assert rec['accepted'] is True
        assert rec['lost_assertions'] == ['sets fillfactor 90']
        assert rec['tokens']['after'] is not None

    def test_cli_rejects_and_flags_easy_evals(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        args = ('compact-gate', '--none', '0.9', '--full', '1', '--compact', '1')
        assert cli_run(ws, *args) == 1
        assert 'evals do not measure the skill' in capsys.readouterr().err
        assert json.loads(ws.compact_gate_path.read_text())['tokens'] is None
        assert (
            cli_run(ws, 'compact-gate', '--none', '2', '--full', '1', '--compact', '1')
            == 2
        )


class TestLayaShim:
    def test_compact_flag_routes_to_compact_verify(
        self, ws: Workspace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import verify_laya  # noqa: PLC0415

        seen: list[tuple[str, bool]] = []
        monkeypatch.setattr(
            verify, 'run', lambda w, a: seen.append(('compact', a.laya)) or 0
        )
        monkeypatch.setattr(
            verify_laya.verify, 'run', lambda w, a: seen.append(('emit', a.laya)) or 0
        )
        base = ['--slug', ws.slug, '--base', str(ws.dir.parent)]
        assert verify_laya.main([*base, '--compact']) == 0
        assert verify_laya.main(base) == 0
        assert seen == [('compact', True), ('emit', True)]


class TestApplyRevert:
    def snapshot(self, root: Path) -> dict[str, str]:
        return layout.read_tree(root)

    def test_apply_backs_up_then_swaps_and_revert_restores(self, ws: Workspace) -> None:
        out = skill(ws)
        before = self.snapshot(out)
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 0
        assert self.snapshot(ws.full_dir) == before
        assert self.snapshot(out) == self.snapshot(ws.compact_dir)
        assert not (out / 'references' / 'SOURCES.md').exists()
        assert not list(out.parent.glob('.*a2s*'))
        assert cli_run(ws, 'compact', '--revert') == 0
        assert self.snapshot(out) == before
        assert not ws.full_dir.exists()

    def test_apply_is_refused_twice_and_on_hard_failures(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        out = skill(ws)
        before = self.snapshot(out)
        stage(ws, COMPACT_HUB + '\nSee references/SOURCES.md\n')
        assert cli_run(ws, 'compact', '--apply') == 1
        assert self.snapshot(out) == before
        assert not ws.full_dir.exists()
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 0
        assert cli_run(ws, 'compact', '--apply') == 1
        assert 'already compacted' in capsys.readouterr().err

    def test_refuses_to_touch_a_skill_emit_did_not_generate(self, ws: Workspace) -> None:
        out = skill(ws)
        (out / 'references' / 'SOURCES.md').unlink()
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 1
        assert not ws.full_dir.exists()

    def test_refuses_symlinked_output_and_leftover_temp_dirs(
        self, ws: Workspace, tmp_path: Path
    ) -> None:
        out = skill(ws)
        stage(ws)
        leftover = out.with_name(f'.{out.name}.a2s-compact-old')
        leftover.mkdir()
        assert cli_run(ws, 'compact', '--apply') == 1
        assert leftover.exists()
        assert (out / 'SKILL.md').read_text() != COMPACT_HUB
        leftover.rmdir()
        link = tmp_path / 'link'
        os.symlink(out, link)
        assert cli_run(ws, 'compact', '--apply', '--out', str(link)) == 1

    def test_revert_needs_a_backup_and_a_compacted_skill(self, ws: Workspace) -> None:
        assert cli_run(ws, 'compact', '--revert') == 1
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 0
        shutil.rmtree(skill(ws))
        shutil.copytree(ws.full_dir, skill(ws))
        assert cli_run(ws, 'compact', '--revert') == 1

    def test_plain_verify_points_at_compact_verify_once_compacted(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        stage(ws)
        assert cli_run(ws, 'compact', '--apply') == 0
        assert cli_run(ws, 'verify') == 2
        assert 'compact-verify' in capsys.readouterr().err

    def test_swap_in_restores_the_old_skill_when_the_rename_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        out, source = tmp_path / 'skill', tmp_path / 'new'
        out.mkdir()
        (out / 'a').write_text('old')
        source.mkdir()
        (source / 'a').write_text('new')
        real = Path.rename

        def flaky(self: Path, target: str | Path) -> Path:
            if self.name.endswith('compact-stage'):
                raise OSError('boom')
            return real(self, target)

        monkeypatch.setattr(Path, 'rename', flaky)
        with pytest.raises(OSError, match='boom'):
            swap._swap_in(out, source)
        assert (out / 'a').read_text() == 'old'
        assert not list(tmp_path.glob('.*'))
