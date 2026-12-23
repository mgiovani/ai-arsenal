import argparse
import json
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from urllib.parse import urldefrag, urlsplit

from anything_to_skill import sources
from anything_to_skill.cli_args import _emit, _find, _workspace_args
from anything_to_skill.compact import (
    brief as compact_brief,
    freeze as compact_freeze,
    gate as compact_gate,
    swap as compact_swap,
    verify as compact_verify,
)
from anything_to_skill.core.models import EFFORT_BUDGET, source_label
from anything_to_skill.core.workspace import Ctx, Workspace, WorkspaceError
from anything_to_skill.emit import verify, write
from anything_to_skill.page_edits import (
    REQUEUE_STATUSES,
    cmd_drop,
    cmd_requeue,
    cmd_undrop,
)
from anything_to_skill.plan import brief, tree
from anything_to_skill.report import cmd_estimate, cmd_status


def cmd_init(args: argparse.Namespace) -> int:
    ws = Workspace.create(args.slug, args.base)
    with ws.open_store() as store:
        if store.get_meta('effort') is None:
            store.set_meta('effort', 'standard')
        for key in ('goal', 'effort', 'out', 'name', 'instructions'):
            value = getattr(args, key)
            if value is not None:
                store.set_meta(key, value)
    print(json.dumps({'slug': ws.slug, 'dir': str(ws.dir)}))
    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    rows = []
    for arg in args.inputs:
        hit = sources.route(arg)
        rows.append(
            {
                'input': arg,
                'source': hit[0] if hit else None,
                'score': hit[1] if hit else 0,
            }
        )
    _emit(
        rows,
        args.json,
        '\n'.join(f'{r["source"] or "none"}\t{r["score"]}\t{r["input"]}' for r in rows),
    )
    return 0


def _normalize(source: str, arg: str) -> str:
    if source == 'local':
        return str(Path(arg).expanduser().resolve())
    return urldefrag(arg.strip())[0]


def cmd_seed(args: argparse.Namespace) -> int:
    inputs = list(args.inputs)
    if args.urls:
        try:
            text = (
                sys.stdin.read()
                if args.urls == '-'
                else Path(args.urls).read_text('utf-8')
            )
        except (OSError, ValueError) as exc:
            print(f'a2s: cannot read --urls {args.urls}: {exc}', file=sys.stderr)
            return 2
        inputs += [ln.strip() for ln in text.splitlines() if ln.strip() and ln[0] != '#']
    ws = _find(args)
    added, existing, rejected = 0, 0, []
    with ws.open_store() as store:
        recorded = store.get_meta('inputs', [])
        for arg in inputs:
            hit = sources.route(arg)
            # userinfo would leak into the emitted skill
            if not hit or (hit[0] != 'local' and urlsplit(arg).username):
                rejected.append(source_label(arg) if hit else arg)
                continue
            uri = _normalize(hit[0], arg)
            if store.get_by_uri(uri):
                existing += 1
                continue
            meta = {'scope': args.scope} if args.scope else {}
            store.add_unit(hit[0], uri, kind='seed', priority=100.0, meta=meta)
            recorded.append({'input': uri, 'source': hit[0]})
            added += 1
        store.set_meta('inputs', recorded)
    print(json.dumps({'added': added, 'existing': existing, 'rejected': rejected}))
    return 0


def _dispatch(module: ModuleType) -> Callable[[argparse.Namespace], int]:
    def call(args: argparse.Namespace) -> int:
        return module.run(_find(args), args)

    return call


def run_command(
    prog: str,
    argv: Sequence[str] | None,
    add_args: Callable[[argparse.ArgumentParser], None],
    run: Callable[[Workspace, argparse.Namespace], int],
) -> int:
    parser = argparse.ArgumentParser(prog=prog)
    _workspace_args(parser)
    add_args(parser)
    args = parser.parse_args(argv)
    try:
        return run(_find(args), args)
    except WorkspaceError as exc:
        print(f'{prog}: {exc}', file=sys.stderr)
        return 2


def run_source(name: str, argv: Sequence[str] | None) -> int:
    module = sources.load_run(name)
    parser = argparse.ArgumentParser(prog=f'ingest-{name}')
    _workspace_args(parser)
    parser.add_argument('--max-pages', type=int, help='stop after this many units')
    parser.add_argument(
        '--allow-private', action='store_true', help='skip SSRF host checks'
    )
    module.add_args(parser)
    args = parser.parse_args(argv)
    try:
        ws = _find(args)
    except WorkspaceError as exc:
        print(f'ingest-{name}: {exc}', file=sys.stderr)
        return 2
    with ws.open_store() as store:
        ctx = Ctx.open(ws, store, args.max_pages, allow_private=args.allow_private)
        summary = module.run(ctx, args)
    print(summary.to_json())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='a2s', description='anything-to-skill pipeline')
    sub = parser.add_subparsers(dest='command', required=True)

    def add(
        name: str, func: Callable[[argparse.Namespace], int], help_: str
    ) -> argparse.ArgumentParser:
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(func=func)
        return sp

    sp = add('init', cmd_init, 'create a workspace and store the interview answers')
    sp.add_argument('slug')
    sp.add_argument('--base', type=Path)
    sp.add_argument('--goal')
    sp.add_argument('--effort', choices=list(EFFORT_BUDGET))
    sp.add_argument('--out', help='output skill directory')
    sp.add_argument('--name', help='skill name override')
    sp.add_argument('--instructions')

    sp = add('detect', cmd_detect, 'route each input to its source handler')
    sp.add_argument('inputs', nargs='+')
    sp.add_argument('--json', action='store_true')

    sp = add('seed', cmd_seed, 'add inputs (and URLs from --urls) as seed units')
    _workspace_args(sp)
    sp.add_argument('inputs', nargs='*')
    sp.add_argument(
        '--urls', metavar='FILE', help='file of URLs, one per line; - for stdin'
    )
    sp.add_argument('--scope', help='URL path prefix that limits the crawl')

    sp = add(
        'drop', cmd_drop, 'keep pages out of the skill (plan honors it at any effort)'
    )
    _workspace_args(sp)
    sp.add_argument('refs', nargs='+', metavar='id|uri')
    sp.add_argument(
        '--reason', required=True, help='why; shown in the plan and SOURCES.md'
    )

    sp = add('undrop', cmd_undrop, 'reverse a drop')
    _workspace_args(sp)
    sp.add_argument('refs', nargs='+', metavar='id|uri')

    sp = add(
        'requeue',
        cmd_requeue,
        'reset pages to pending (or needs_asr) with a fresh retry budget',
    )
    _workspace_args(sp)
    sp.add_argument('refs', nargs='+', metavar='id|uri')
    sp.add_argument('--status', choices=REQUEUE_STATUSES, default='pending')

    for name, func, help_ in (
        ('status', cmd_status, 'per-source totals and throttle events'),
        ('estimate', cmd_estimate, 'corpus tokens, projected LLM tokens, downloads'),
    ):
        sp = add(name, func, help_)
        _workspace_args(sp)
        sp.add_argument('--json', action='store_true')
        if name == 'estimate':
            sp.add_argument(
                '--max-pages',
                type=int,
                help='project the crawl as capped at this many pages',
            )

    for name, module, help_ in (
        ('plan', tree, 'build the reference tree (plan.json)'),
        ('brief', brief, 'write review.md for the LLM pass'),
        ('emit', write, 'write the skill to its output dir'),
        ('verify', verify, 'validate the emitted skill'),
        (
            'evals-freeze',
            compact_freeze,
            'freeze the evals every compaction run is graded on (--force to replace)',
        ),
        (
            'compact-brief',
            compact_brief,
            'write compact-brief.md for the optional compaction',
        ),
        (
            'compact-verify',
            compact_verify,
            'gate the staged compact skill (<ws>/compact)',
        ),
        (
            'compact-gate',
            compact_gate,
            'decide the three-way eval gate and record <ws>/compact-gate.json',
        ),
        (
            'compact',
            compact_swap,
            'swap the verified compact skill in (--apply) or back out (--revert)',
        ),
    ):
        sp = add(name, _dispatch(module), help_)
        _workspace_args(sp)
        module.add_args(sp)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except WorkspaceError as exc:
        print(f'a2s: {exc}', file=sys.stderr)
        return 2
