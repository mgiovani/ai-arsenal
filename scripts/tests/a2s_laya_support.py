import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from anything_to_skill.core.workspace import Workspace
from anything_to_skill.laya import client

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'anything-to-skill' / 'scripts'
)


Policy = Callable[[str, dict[str, Any]], str | None]


Install = Callable[[Policy], 'FakeRouter']


CONFIDENT = 0.9


FOURTH, FIFTH, NEGATED_LINE, MIN_WORD = 4, 5, 4, 5


class FakeRouter:
    # Policy returns description, label, or None (uniform).

    def __init__(self, policy: Policy) -> None:
        self.policy = policy
        self.calls: list[tuple[Any, dict[str, Any]]] = []

    def load(self, _name: str) -> object:
        return object()

    def predict(self, state: str | dict[str, str], qs: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((state, qs))
        text = state['request'] if isinstance(state, dict) else state
        answers = {}
        for name, q in qs.items():
            crit = q['criteria']
            want = self.policy(text, {'name': name, **q})
            key = next((k for k, v in crit.items() if v == want), want)
            rest = (1 - CONFIDENT) / max(1, len(crit) - 1)
            probs = {
                k: (CONFIDENT if k == key else rest) if key in crit else 1 / len(crit)
                for k in crit
            }
            answers[name] = {
                'choice': max(probs, key=probs.__getitem__),
                'probabilities': probs,
            }
        return {'answers': answers}


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Install:
    def install(policy: Policy) -> FakeRouter:
        router = FakeRouter(policy)
        monkeypatch.setattr(client, 'get_router', lambda: router)
        return router

    return install


def build_workspace(
    tmp_path: Path, pages: list[tuple[str, str, str]], plan: dict | None = None
) -> Workspace:
    ws = Workspace.create('demo', tmp_path)
    with ws.open_store() as store:
        store.set_meta('goal', 'postgres indexing performance')
        store.set_meta('effort', 'standard')
        for uri, title, text in pages:
            uid = store.add_unit('web', uri)
            store.finish(uid, text, title=title)
    if plan:
        ws.plan_path.write_text(json.dumps(plan), encoding='utf-8')
    return ws
