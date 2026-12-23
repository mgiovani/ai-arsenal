import argparse
import json
import sys
from collections.abc import Sequence
from urllib.parse import urldefrag

from anything_to_skill.cli_args import _find
from anything_to_skill.core.models import Unit
from anything_to_skill.core.store import Store
from anything_to_skill.plan import tree

REQUEUE_STATUSES = ('pending', 'needs_asr')


def _resolve_unit(store: Store, ref: str) -> Unit | None:
    unit = None
    if ref.isdigit():
        try:
            unit = store.get(int(ref))
        except KeyError:
            return None
    else:
        unit = store.get_by_uri(ref) or store.get_by_uri(urldefrag(ref.strip())[0])
    return unit if unit and unit.kind != 'seed' else None


def _resolve_ids(store: Store, refs: Sequence[str]) -> list[int] | None:
    found = {ref: _resolve_unit(store, ref) for ref in refs}
    if missing := [ref for ref, unit in found.items() if unit is None]:
        print(f'a2s: no such page (id or uri): {", ".join(missing)}', file=sys.stderr)
        return None
    return sorted({unit.id for unit in found.values() if unit})


def _edit_drops(args: argparse.Namespace, *, drop: bool) -> int:
    ws = _find(args)
    with ws.open_store() as store:
        if (ids := _resolve_ids(store, args.refs)) is None:
            return 2
        dropped = store.get_meta(tree.USER_DROPS_KEY, {})
        for uid in ids:
            if drop:
                dropped[str(uid)] = args.reason
            else:
                dropped.pop(str(uid), None)
        store.set_meta(tree.USER_DROPS_KEY, dropped)
    print(json.dumps({'drop' if drop else 'undrop': ids, 'now_dropped': len(dropped)}))
    return 0


def cmd_drop(args: argparse.Namespace) -> int:
    return _edit_drops(args, drop=True)


def cmd_undrop(args: argparse.Namespace) -> int:
    return _edit_drops(args, drop=False)


def cmd_requeue(args: argparse.Namespace) -> int:
    ws = _find(args)
    with ws.open_store() as store:
        if (ids := _resolve_ids(store, args.refs)) is None:
            return 2
        for uid in ids:
            store.mark(uid, args.status)
    print(json.dumps({'requeued': ids, 'status': args.status}))
    return 0
