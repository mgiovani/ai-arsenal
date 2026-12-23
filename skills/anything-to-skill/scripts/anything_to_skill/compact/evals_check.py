import re

from anything_to_skill.compact import freeze
from anything_to_skill.core.models import Finding
from anything_to_skill.emit.verify import (
    process_assertions,
)

_REF_PATH = re.compile(r'references/[\w\-./]*[\w/]')


def _evals(tree: dict[str, str], frozen: str | None) -> list[Finding]:
    raw = tree.get('evals/evals.json')
    if raw is None:
        return [Finding('evals-missing', 'evals/evals.json is missing', None, 'hard')]
    try:
        cases = freeze.cases(raw)
        want = freeze.cases(frozen) if frozen else []
    except ValueError as exc:
        return [Finding('evals-invalid', f'evals/evals.json: {exc}', None, 'hard')]
    out = process_assertions(raw, 'hard')
    have = {c.get('id'): c for c in cases}
    if len(have) != len(cases):
        out.append(
            Finding('eval-changed', 'evals/evals.json repeats an eval id', None, 'hard')
        )
    for case in want:
        got = have.pop(case.get('id'), None)
        if got is None:
            out.append(
                Finding(
                    'eval-dropped',
                    f'frozen eval {case.get("id")!r} is missing; evals are never edited during compaction',
                    None,
                    'hard',
                )
            )
        elif (got.get('prompt'), got.get('assertions')) != (
            case.get('prompt'),
            case.get('assertions'),
        ):
            out.append(
                Finding(
                    'eval-changed',
                    f'eval {case.get("id")!r} differs from the frozen set (prompt or assertions); '
                    'restore compact/evals/evals.json with `compact-brief` or `evals-freeze`',
                    None,
                    'hard',
                )
            )
    out += [
        Finding(
            'eval-added',
            f'eval {i!r} is not in the frozen set; evals are never edited during compaction',
            None,
            'hard',
        )
        for i in have
    ]
    stale = set(_REF_PATH.findall(tree.get('evals/trigger-eval.json', '')))
    out += [
        Finding(
            'eval-stale-ref',
            f'trigger-eval mentions {path}, which is not in the compact skill',
            None,
            'hard',
        )
        for path in sorted(stale)
        if path not in tree
        and not any(rel.startswith(path.rstrip('/') + '/') for rel in tree)
    ]
    if 'evals/trigger-eval.json' not in tree:
        out.append(
            Finding(
                'trigger-eval-missing', 'evals/trigger-eval.json is missing', None, 'warn'
            )
        )
    return out
