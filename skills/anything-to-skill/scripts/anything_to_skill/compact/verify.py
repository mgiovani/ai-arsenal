import argparse
import json
import re
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from anything_to_skill.compact import freeze, layout
from anything_to_skill.compact.content import MAX_AUTHORED_BLOCKS, _file, corpus_lines
from anything_to_skill.compact.evals_check import _evals
from anything_to_skill.core.models import Finding
from anything_to_skill.core.store import Store
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.emit.verify import (
    ALLOWED_KEYS,
    MAX_SKILL_LINES,
    _frontmatter_keys,
    _quick_validate,
    _skill_dir,
)
from anything_to_skill.emit.write import skill_name
from anything_to_skill.scan import quotes


def add_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--dir', help='staged skill (default: <workspace>/compact)')
    parser.add_argument(
        '--laya',
        action='store_true',
        help='also flag prose sentences the corpus does not back (advisory)',
    )


def _hub(text: str, expected: str) -> list[Finding]:
    keys = _frontmatter_keys(text)
    out: list[Finding] = []
    if keys is None:
        return [Finding('frontmatter', 'SKILL.md has no frontmatter', 1, 'hard')]
    if extra := sorted(set(keys) - ALLOWED_KEYS):
        out.append(
            Finding(
                'frontmatter',
                f'unexpected frontmatter keys: {", ".join(extra)}',
                1,
                'hard',
            )
        )
    fm_name = re.search(r'^name:\s*(\S+)', text, re.MULTILINE)
    if not fm_name or fm_name.group(1).strip('"\'') != expected:
        out.append(Finding('name', f'frontmatter name must stay {expected!r}', 1, 'hard'))
    lines = text.count('\n') + 1
    if lines >= MAX_SKILL_LINES:
        out.append(
            Finding(
                'limits',
                f'SKILL.md has {lines} lines (max {MAX_SKILL_LINES - 1})',
                None,
                'hard',
            )
        )
    elif lines > layout.MAX_HUB_LINES:
        out.append(
            Finding(
                'hub-long',
                f'SKILL.md has {lines} lines (target {layout.MAX_HUB_LINES})',
                None,
                'warn',
            )
        )
    return out


def _laya(root: Path, store: Store) -> list[Finding]:
    from anything_to_skill.laya import client, factcheck, questions  # noqa: PLC0415

    client.get_router()
    findings: list[Finding] = []
    check_attribution = factcheck._check_attribution  # noqa: SLF001
    tally = questions._Tally()  # noqa: SLF001
    check_attribution(sorted(root.rglob('*.md')), store, tally, findings)
    return [f for f in findings if f.rule == 'laya-unsupported']


def check(ws: Workspace, root: Path, *, laya: bool = False) -> dict[str, Any]:
    rows: list[dict[str, Any]] = []

    def add(rel: str, findings: list[Finding]) -> None:
        rows.extend({'file': rel, **asdict(f)} for f in findings)

    tree = layout.read_tree(root)
    if 'SKILL.md' not in tree:
        add(
            'SKILL.md',
            [Finding('hub-missing', f'no SKILL.md under {root}', None, 'hard')],
        )
        return _report(root, rows, {}, [])
    emitted = _skill_dir(ws, None)
    baseline = layout.read_tree(layout.original_dir(ws, emitted))
    authored: list[tuple[str, int]] = []
    with ws.open_store() as store:
        expected = skill_name(ws, store.get_meta('name'))
        corpus = quotes.load_corpus(store)
        uris = sorted(
            {
                u.uri
                for u in store.units()
                if u.kind != 'seed' and u.uri.startswith('http')
            }
        )
        ctx = (corpus, corpus_lines(store), uris)
        for rel, text in tree.items():
            if rel.endswith('.md'):
                findings, marked = _file(rel, text, root, ctx)
                add(rel, findings)
                authored += [(rel, line) for line in marked]
        if laya:
            try:
                add('(laya)', _laya(root, store))
            except Exception as exc:  # noqa: BLE001 - advisory only
                add(
                    '(laya)',
                    [
                        Finding(
                            'laya-unavailable', f'fact-check skipped: {exc}', None, 'warn'
                        )
                    ],
                )
    add('SKILL.md', _hub(tree['SKILL.md'], expected))
    for rel in tree:
        if Path(rel).name in ('SOURCES.md', 'INDEX.md'):
            add(
                rel,
                [
                    Finding(
                        'mirror-file',
                        'a compact skill carries no source mirror files',
                        None,
                        'hard',
                    )
                ],
            )
    add('SKILL.md', _authored_cap(authored))
    add('evals', _evals(tree, freeze.load(ws) or baseline.get('evals/evals.json')))
    qv = _quick_validate(root)
    add(
        'SKILL.md',
        [Finding('quick_validate', e, None, 'hard') for e in qv.get('errors', [])],
    )
    add(
        'SKILL.md',
        [Finding('quick_validate', w, None, 'warn') for w in qv.get('warnings', [])],
    )
    before, after = layout.sizes(baseline), layout.sizes(tree)
    add('references', _budget(before, after))
    return _report(root, rows, {'before': before, 'after': after}, authored)


def _authored_cap(authored: list[tuple[str, int]]) -> list[Finding]:
    if not authored:
        return []
    severity = 'hard' if len(authored) > MAX_AUTHORED_BLOCKS else 'warn'
    where = ', '.join(f'{rel}:{line}' for rel, line in authored)
    return [
        Finding(
            'authored-code',
            f'{len(authored)} authored code block(s) not checked against the corpus (max {MAX_AUTHORED_BLOCKS}): {where}',
            None,
            severity,
        )
    ]


def _budget(before: dict[str, int], after: dict[str, int]) -> list[Finding]:
    cap = int(before.get('mirror', 0) * layout.MAX_REFERENCE_SHARE)
    if cap and after.get('references', 0) > cap:
        return [
            Finding(
                'budget',
                f'references total {after["references"]} tok, target at most ~{cap} tok',
                None,
                'warn',
            )
        ]
    return []


def _report(
    root: Path, rows: list[dict[str, Any]], tokens: dict[str, Any], authored: list[Any]
) -> dict[str, Any]:
    hard = sum(r['severity'] == 'hard' for r in rows)
    before, after = tokens.get('before', {}), tokens.get('after', {})
    return {
        'dir': str(root),
        'ok': hard == 0,
        'hard': hard,
        'warn': len(rows) - hard,
        'tokens': {
            'before': before.get('total'),
            'after': after.get('total'),
            'saved_pct': round(100 * (1 - after['total'] / before['total']), 1)
            if before.get('total')
            else None,
            'hub_before': before.get('hub'),
            'hub_after': after.get('hub'),
            'references_after': after.get('references'),
            'mirror_before': before.get('mirror'),
        },
        'authored_blocks': len(authored),
        'findings': rows,
    }


def run(ws: Workspace, args: argparse.Namespace) -> int:
    root = Path(args.dir).expanduser().resolve() if args.dir else ws.compact_dir
    if not root.is_dir():
        print(
            f'compact-verify: {root} does not exist; write the compact skill there first',
            file=sys.stderr,
        )
        return 2
    report = check(ws, root, laya=args.laya)
    ws.compact_verify_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    for r in report['findings']:
        if r['severity'] == 'hard':
            print(
                f'HARD {r["file"]}:{r["line"] or "-"} {r["rule"]}: {r["message"]}',
                file=sys.stderr,
            )
    t = report['tokens']
    print(
        f'compact-verify: {report["hard"]} hard, {report["warn"]} warn; tokens {t["before"]} -> {t["after"]} '
        f'({t["saved_pct"]}% saved), hub {t["hub_before"]} -> {t["hub_after"]} -> {ws.compact_verify_path}'
    )
    return 0 if report['ok'] else 1
