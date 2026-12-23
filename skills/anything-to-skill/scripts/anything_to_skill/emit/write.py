import argparse
import json
import os
import re
import shutil
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from anything_to_skill.core.models import Unit
from anything_to_skill.core.store import Store
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.emit.eval_files import _eval_files
from anything_to_skill.emit.frames import _frame_slugs, _frame_target, _relink_frames
from anything_to_skill.emit.hub import (
    _clean_description,
    _default_body,
    _default_description,
    _frontmatter_description,
    _ref_path,
)
from anything_to_skill.emit.link import link_skill
from anything_to_skill.emit.sources_md import _sources_md
from anything_to_skill.emit.stage import _check_json, _put, _read_authored
from anything_to_skill.emit.templates import render
from anything_to_skill.plan.index import render_index
from anything_to_skill.plan.pack import render_file
from anything_to_skill.plan.priority import slugify
from anything_to_skill.scan import quotes


def add_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--out', help='skill directory (default: the init --out answer)')
    parser.add_argument(
        '--replace',
        action='store_true',
        help='overwrite an earlier emit (only dirs holding references/SOURCES.md)',
    )
    parser.add_argument(
        '--link-claude',
        action='store_true',
        help='also link .claude/skills/<name> to the emitted skill',
    )


def skill_name(ws: Workspace, meta_name: str | None) -> str:
    # emit and verify must resolve same directory
    plan_name = None
    if ws.plan_path.exists():
        plan_name = json.loads(ws.plan_path.read_text('utf-8')).get('skill_name')
    return slugify(plan_name or meta_name or ws.slug)[:64] or 'skill'


def _unit_ids(entry: dict[str, Any]) -> list[int]:
    return [u['id'] if isinstance(u, dict) else int(u) for u in entry.get('units', [])]


def _file_body(
    entry: dict[str, Any], units: dict[int, Unit], texts: dict[int, str]
) -> str:
    # plan slices keep split pages split
    ids = [i for i in _unit_ids(entry) if i in units]
    first = units[ids[0]]
    parts = entry.get('parts') or [
        {'unit': i, 'start': 0, 'end': len(texts[i])} for i in ids
    ]
    title = entry.get('title') or first.title or first.source_label()
    return render_file(
        {
            **entry,
            'parts': parts,
            'title': title,
            'summary': entry.get('summary') or title,
        },
        units,
        texts,
    )


def _build(
    stage: Path,
    ws: Workspace,
    store: Store,
    plan: dict[str, Any],
    meta: dict[str, Any],
    name: str,
    authored: dict[str, str],
) -> dict[str, Any]:
    everything = {u.id: u for u in store.units() if u.kind != 'seed'}
    units = {i: u for i, u in everything.items() if u.status == 'done'}
    planned = {
        uid
        for section in plan.get('sections', [])
        for entry in section.get('files', [])
        for uid in _unit_ids(entry)
    }
    texts = {uid: store.read_markdown(uid) for uid in units if uid in planned}
    topic = meta.get('goal') or name
    slugs = _frame_slugs(plan, units)
    files_by_unit: dict[int, list[str]] = {}
    bodies: dict[str, str] = {}
    for section in plan.get('sections', []):
        for entry in section.get('files', []):
            rel = _ref_path(entry)
            bodies[f'references/{rel}'] = _relink_frames(
                _file_body(entry, units, texts), f'references/{rel}', slugs
            )
            for uid in _unit_ids(entry):
                files_by_unit.setdefault(uid, []).append(rel)

    def locate_for(from_rel: str) -> Callable[[int, str], str | None]:
        def locate(uid: int, quote: str) -> str | None:
            cands = files_by_unit.get(uid, [])
            if not cands:
                return None
            needle = quotes.normalize(quote)
            pick = next(
                (
                    c
                    for c in cands
                    if len(cands) == 1
                    or needle in quotes.normalize(bodies[f'references/{c}'])
                ),
                cands[0],
            )
            return os.path.relpath(f'references/{pick}', str(Path(from_rel).parent))

        return locate

    for rel, text in bodies.items():
        _put(stage, rel, text)

    kinds: dict[int, str] | None = None
    if ws.judge_path.exists():
        kinds = {
            int(k): v
            for k, v in json.loads(ws.judge_path.read_text('utf-8'))
            .get('kind', {})
            .items()
        }
    _put(stage, 'references/INDEX.md', render_index(plan, kinds))
    _put(
        stage,
        'references/SOURCES.md',
        _sources_md(plan, units, meta, files_by_unit, everything),
    )

    hub = authored.get('SKILL.md')
    description, body = _frontmatter_description(hub) if hub else (None, '')
    if not hub:
        body = _default_body(
            name, topic, plan, 'references/best-practices.md' in authored
        )
    if not description:
        print(
            'emit: warning: authored/SKILL.md has no description in its frontmatter; '
            'using the generic default',
            file=sys.stderr,
        )
    description = _clean_description(
        description or _default_description(topic, plan, len(units))
    )
    authored = {
        **authored,
        'SKILL.md': render(
            'SKILL.md.tmpl',
            name=name,
            description=json.dumps(description, ensure_ascii=False),
            body=body.rstrip() + '\n',
        ),
    }
    written: list[str] = []
    for rel, text in authored.items():
        linked = _relink_frames(
            quotes.rewrite_markers(text, {}, locate_for(rel)), rel, slugs
        )
        written.append(linked)
        _put(stage, rel, linked)

    evals, trigger = _eval_files(name, topic, plan)
    for fname, generated in (('evals.json', evals), ('trigger-eval.json', trigger)):
        custom = ws.authored_dir / fname
        _put(
            stage, f'evals/{fname}', _check_json(custom) if custom.exists() else generated
        )

    frames = ws.dir / 'frames'
    on_disk = (
        {_frame_target(p.name, slugs): p for p in frames.iterdir() if p.is_file()}
        if frames.is_dir()
        else {}
    )
    used = {
        m.group(1)
        for text in (*bodies.values(), *written)
        for m in re.finditer(r'\]\([./]*assets/frames/([^)\s]+)\)', text)
    }
    for target in sorted(used & on_disk.keys()):
        dest = stage / 'assets' / 'frames' / target
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(on_disk[target], dest)
    return {'reference_files': len(bodies), 'units': len(files_by_unit)}


def run(ws: Workspace, args: argparse.Namespace) -> int:
    if not ws.plan_path.exists():
        print('emit: no plan.json; run `a2s.py plan` first', file=sys.stderr)
        return 2
    plan = json.loads(ws.plan_path.read_text('utf-8'))
    with ws.open_store() as store:
        meta = store.all_meta()
        name = skill_name(ws, meta.get('name'))
        out_arg = args.out or meta.get('out')
        out = Path(out_arg).expanduser() if out_arg else Path('.agents/skills') / name
        out = out.resolve() if out.is_absolute() else (Path.cwd() / out).resolve()

        if os.path.lexists(out):
            if not args.replace:
                print(
                    f'emit: {out} exists; pass --replace to overwrite an earlier emit',
                    file=sys.stderr,
                )
                return 1
            if not (out / 'references' / 'SOURCES.md').exists():
                print(
                    f'emit: {out} was not generated by emit; refusing to replace it',
                    file=sys.stderr,
                )
                return 1

        authored = _read_authored(ws)
        corpus = quotes.load_corpus(store)
        findings = [
            (rel, f)
            for rel, text in authored.items()
            for f in quotes.verify(text, store, corpus)
        ]
        for rel, f in findings:
            if f.severity != 'hard':
                print(
                    f'emit: warning: {rel}:{f.line or "-"} {f.rule}: {f.message}',
                    file=sys.stderr,
                )
        problems = [(rel, f) for rel, f in findings if f.severity == 'hard']
        if problems:
            for rel, f in problems:
                print(
                    f'emit: {rel}:{f.line or "-"} {f.rule}: {f.message}', file=sys.stderr
                )
            print(
                'emit: fix the authored files and re-run; nothing was written',
                file=sys.stderr,
            )
            return 1

        stage = out.with_name(f'.{out.name}.a2s-stage')
        backup = out.with_name(f'.{out.name}.a2s-old')
        shutil.rmtree(stage, ignore_errors=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        moved = False
        try:
            stats = _build(stage, ws, store, plan, meta, name, authored)
            if os.path.lexists(out):
                shutil.rmtree(backup, ignore_errors=True)
                out.rename(backup)
                moved = True
            stage.rename(out)
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            if moved:
                backup.rename(out)
            raise
        shutil.rmtree(backup, ignore_errors=True)

    result = {'skill': str(out), 'name': name, **stats}
    code = 0
    if args.link_claude:
        try:
            result['link'] = str(
                link_skill(out, Path.cwd() / '.claude' / 'skills' / name)
            )
        except FileExistsError as exc:
            print(f'emit: {exc}', file=sys.stderr)
            code = 1  # skill emitted, but the link was refused
    print(json.dumps(result))
    return code
