# detect stays stdlib-only: routing never imports torch

import importlib
from types import ModuleType

# tie-break order; web is the fallback, last
NAMES = ('youtube', 'local', 'web')


def _module(name: str, part: str) -> ModuleType:
    if name not in NAMES:
        raise ValueError(f'unknown source {name!r}; expected one of {", ".join(NAMES)}')
    return importlib.import_module(f'anything_to_skill.sources.{name}.{part}')


def scores(arg: str) -> dict[str, int]:
    return {name: _module(name, 'detect').detect(arg) for name in NAMES}


def route(arg: str) -> tuple[str, int] | None:
    ranked = scores(arg)
    best = max(NAMES, key=lambda n: ranked[n])
    return (best, ranked[best]) if ranked[best] > 0 else None


def load_run(name: str) -> ModuleType:
    return _module(name, 'run')
