# ruff: noqa: E501, PLR2004, PTH115, PTH117
import json
import os
from pathlib import Path

import pytest
from anything_to_skill.core.tokens import count
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.plan.pack import pack_files

from scripts.tests import a2s_emit_scan_support
from scripts.tests.a2s_emit_scan_support import (
    FENCE,
    PAGE_A,
    SQL,
    author,
    hub,
    run_cli,
    skill_dir,
)

ws = a2s_emit_scan_support.ws


class TestEmit:
    def test_authored_files_frontmatter_and_rewrite(self, ws: Workspace) -> None:
        author(ws, hub(extra_fm='allowed-tools: Bash\ncontext: fork\n'))
        author(
            ws,
            '# Best\n\nAutovacuum matters (src: 2 "reclaims dead tuples").\n',
            'best-practices.md',
        )
        (ws.authored_dir / 'examples').mkdir()
        author(ws, f'# Ex\n\n{FENCE}sql\n{SQL}\n{FENCE}\n', 'examples/idx.md')
        assert run_cli(ws, 'emit') == 0
        root = skill_dir(ws)
        skill = (root / 'SKILL.md').read_text()
        head = skill.split('---')[1]
        assert {ln.split(':')[0] for ln in head.strip().splitlines()} == {
            'name',
            'description',
        }
        assert 'name: pg-best-practices' in head
        assert '(src:' not in skill
        assert '[source](references/indexes/btree.md)' in skill
        best = (root / 'references' / 'best-practices.md').read_text()
        assert '[source](ops/vacuum.md)' in best
        assert (root / 'references' / 'examples' / 'idx.md').exists()

    def test_bad_grounding_writes_nothing(
        self, ws: Workspace, capsys: pytest.CaptureFixture[str]
    ) -> None:
        author(ws, hub(body_extra='\n(src: 1 "invented sentence that is absent")\n'))
        assert run_cli(ws, 'emit') == 1
        assert not skill_dir(ws).exists()
        assert 'quote-unverified' in capsys.readouterr().err

    def test_split_unit_links_the_file_holding_the_quote(self, ws: Workspace) -> None:
        plan = json.loads(ws.plan_path.read_text())
        cut = PAGE_A.index('Partial')
        files = plan['sections'][0]['files']
        files[0]['parts'] = [{'unit': 1, 'start': 0, 'end': cut}]
        files.append(
            {
                'path': 'indexes/more.md',
                'title': 'More',
                'units': [1],
                'tokens': 10,
                'kind': 'reference',
                'summary': 'more',
                'parts': [{'unit': 1, 'start': cut, 'end': len(PAGE_A)}],
            }
        )
        ws.plan_path.write_text(json.dumps(plan))
        author(
            ws,
            hub(body_extra='\nMore (src: 1 "Partial indexes keep the index small").\n'),
        )
        assert run_cli(ws, 'emit') == 0
        skill = (skill_dir(ws) / 'SKILL.md').read_text()
        assert (
            '"Partial indexes keep the index small" [source](references/indexes/more.md)'
            in skill
        )
        first = (skill_dir(ws) / 'references/indexes/btree.md').read_text()
        assert 'Partial' not in first

    def test_oversized_page_is_emitted_as_parts_not_copies(self, ws: Workspace) -> None:
        text = '# Big\n\n' + ''.join(
            f'## Sec {i}\n\n' + f'word{i} ' * 700 + '\n\n' for i in range(30)
        )
        with ws.open_store() as st:
            uid = st.add_unit('web', 'https://example.com/docs/big')
            st.finish(uid, text, title='Big')
            unit = st.get(uid)
        entries = pack_files([unit], {uid: text})
        assert len(entries) > 1
        plan = json.loads(ws.plan_path.read_text())
        plan['sections'][1]['files'] = [
            {**e, 'path': f'ops/{e["name"]}'} for e in entries
        ]
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        emitted = [
            (skill_dir(ws) / 'references' / 'ops' / e['name']).read_text()
            for e in entries
        ]
        assert all(count(body) <= 8000 for body in emitted)
        joined = '\n'.join(emitted)
        for i in range(30):
            assert joined.count(f'## Sec {i}\n') == 1

    def test_refuses_existing_output_unless_replace_of_generated(
        self, ws: Workspace
    ) -> None:
        assert run_cli(ws, 'emit') == 0
        assert run_cli(ws, 'emit') == 1
        assert run_cli(ws, 'emit', '--replace') == 0
        root = skill_dir(ws)
        (root / 'references' / 'SOURCES.md').unlink()
        (root / 'mine.txt').write_text('hand written')
        assert run_cli(ws, 'emit', '--replace') == 1
        assert (root / 'mine.txt').exists()

    def test_link_claude_is_relative_and_never_clobbers(self, ws: Workspace) -> None:
        assert run_cli(ws, 'emit', '--link-claude') == 0
        link = Path.cwd() / '.claude' / 'skills' / 'pg-best-practices'
        assert link.is_symlink()
        assert not os.path.isabs(os.readlink(link))
        assert link.resolve() == skill_dir(ws).resolve()
        assert run_cli(ws, 'emit', '--replace', '--link-claude') == 0

    def test_refused_link_makes_emit_exit_nonzero(self, ws: Workspace) -> None:
        blocker = Path.cwd() / '.claude' / 'skills' / 'pg-best-practices'
        blocker.parent.mkdir(parents=True)
        blocker.write_text('mine')
        assert run_cli(ws, 'emit', '--link-claude') == 1
        assert blocker.read_text() == 'mine'
        assert (skill_dir(ws) / 'SKILL.md').exists()

    def test_missing_plan_is_an_error(self, ws: Workspace) -> None:
        ws.plan_path.unlink()
        assert run_cli(ws, 'emit') == 2

    def test_frame_links_are_relative_and_only_used_frames_are_copied(
        self, ws: Workspace
    ) -> None:
        (ws.dir / 'frames').mkdir()
        (ws.dir / 'frames' / 'f1.png').write_bytes(b'\x89PNG')
        (ws.dir / 'frames' / 'unused.png').write_bytes(b'\x89PNG')
        with ws.open_store() as st:
            st.finish(2, '# Vacuum\n\n![frame at 00:10](assets/frames/f1.png)\n')
        assert run_cli(ws, 'emit') == 0
        skill = skill_dir(ws)
        assert (
            '](../../assets/frames/f1.png)'
            in (skill / 'references/ops/vacuum.md').read_text()
        )
        assert (skill / 'assets/frames/f1.png').exists()
        assert not (skill / 'assets/frames/unused.png').exists()
        assert run_cli(ws, 'verify') == 0

    def test_video_frames_are_filed_under_the_video_slug_by_timestamp(
        self, ws: Workspace
    ) -> None:
        frames = ws.dir / 'frames'
        frames.mkdir()
        (frames / '-uW5-TaVXu4-00121.png').write_bytes(b'\x89PNG')
        (frames / '-uW5-TaVXu4-00261.png').write_bytes(b'\x89PNG')
        with ws.open_store() as st:
            uid = st.add_unit('youtube', 'https://youtu.be/x', kind='video')
            st.finish(
                uid,
                '# Talk\n\n## Intro [00:00]\n\n![frame at 02:01](assets/frames/-uW5-TaVXu4-00121.png)\n',
                title='Talk',
                meta={'video_id': '-uW5-TaVXu4'},
            )
        plan = json.loads(ws.plan_path.read_text())
        plan['videos'] = {str(uid): 'context-windows'}
        plan['sections'].append(
            {
                'slug': 'context-windows',
                'title': 'Talk',
                'files': [
                    {
                        'path': 'context-windows/intro.md',
                        'units': [uid],
                        'tokens': 20,
                        'kind': 'concept',
                        'summary': 'Intro',
                    }
                ],
            }
        )
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        skill = skill_dir(ws)
        assert (
            '](../../assets/frames/context-windows/02-01.png)'
            in (skill / 'references/context-windows/intro.md').read_text()
        )
        assert (skill / 'assets/frames/context-windows/02-01.png').exists()
        assert not (skill / 'assets/frames/context-windows/04-21.png').exists()
        assert not list((skill / 'assets/frames').glob('*.png'))
        assert run_cli(ws, 'verify') == 0

    def test_verify_flags_a_missing_image(self, ws: Workspace) -> None:
        assert run_cli(ws, 'emit') == 0
        ref = skill_dir(ws) / 'references/ops/vacuum.md'
        ref.write_text(ref.read_text() + '\n![x](../../assets/frames/gone.png)\n')
        assert run_cli(ws, 'verify') == 0
        rules = [f['rule'] for f in json.loads(ws.verify_path.read_text())['findings']]
        assert 'image-missing' in rules

    def test_local_uri_does_not_leak_absolute_path(self, ws: Workspace) -> None:
        with ws.open_store() as st:
            uid = st.add_unit(
                'local',
                Path('/home/someone/private/notes.md').as_uri(),
                hint={'path': 'notes.md'},
            )
            st.finish(uid, 'Some private note content here.')
            bare = st.add_unit('local', 'file:///home/someone/private/plain.md')
            st.finish(bare, 'Another private note content here.')
        plan = json.loads(ws.plan_path.read_text())
        plan['sections'][1]['files'] += [
            {
                'path': f'ops/{name}.md',
                'units': [i],
                'tokens': 8,
                'kind': 'reference',
                'summary': name,
            }
            for name, i in (('notes', uid), ('plain', bare))
        ]
        ws.plan_path.write_text(json.dumps(plan))
        assert run_cli(ws, 'emit') == 0
        text = '\n'.join(p.read_text() for p in skill_dir(ws).rglob('*.md'))
        assert '/home/someone' not in text
        assert 'notes.md' in text
        assert 'plain.md' in text

    def test_emit_survives_a_done_seed_unit(self, ws: Workspace) -> None:
        with ws.open_store() as st:
            seed = st.add_unit('local', '/some/dir', kind='seed')
            st.mark(seed, 'done')
        assert run_cli(ws, 'emit') == 0
        assert run_cli(ws, 'verify') == 0
