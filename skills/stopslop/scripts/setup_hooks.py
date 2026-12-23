#!/usr/bin/env python3
# ruff: noqa: T201 -- prints are the UI of this tool
import argparse
import copy
import difflib
import json
import os
import shutil
import sys
import time
from pathlib import Path

HOOK_SCRIPT = Path(__file__).resolve().with_name('lint_edit.py')
MARKER = 'stopslop/scripts/lint_edit.py'
EVENT = 'PostToolUse'
MATCHER = 'Edit|Write'


def config_path(agent: str, scope: str, project: Path) -> Path:
    if agent == 'codex':
        if scope == 'local':
            sys.exit('Codex has no local scope: use --scope user or project.')
        home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
        return (project / '.codex' if scope == 'project' else home) / 'hooks.json'
    home = Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    name = 'settings.local.json' if scope == 'local' else 'settings.json'
    return (home if scope == 'user' else project / '.claude') / name


def hook_command(scope: str, project: Path) -> str:
    script = str(HOOK_SCRIPT)
    if scope == 'project':
        if not HOOK_SCRIPT.is_relative_to(project):
            sys.exit(
                f'{HOOK_SCRIPT} is outside {project}, so teammates would not have it. '
                'Install the skill in the project first, or use --scope user.'
            )
        script = f'$(git rev-parse --show-toplevel)/{HOOK_SCRIPT.relative_to(project)}'
    return (
        'command -v stopslop >/dev/null && command -v python3 >/dev/null || exit 0; '
        f'python3 "{script}"'
    )


def is_ours(handler: dict) -> bool:
    return MARKER in handler.get('command', '')


def without_hook(config: dict) -> dict:
    config = copy.deepcopy(config)
    groups = config.get('hooks', {}).get(EVENT)
    if not groups:
        return config
    kept = []
    for group in groups:
        rest = [handler for handler in group['hooks'] if not is_ours(handler)]
        if rest:
            kept.append({**group, 'hooks': rest})
    if kept:
        config['hooks'][EVENT] = kept
        return config
    del config['hooks'][EVENT]
    if not config['hooks']:
        del config['hooks']
    return config


def with_hook(config: dict, command: str) -> dict:
    groups = config.get('hooks', {}).get(EVENT, [])
    installed = [h['command'] for g in groups for h in g['hooks'] if is_ours(h)]
    if installed == [command]:
        return config
    config = without_hook(config)
    handler = {'type': 'command', 'command': command, 'timeout': 15}
    entry = {'matcher': MATCHER, 'hooks': [handler]}
    config.setdefault('hooks', {}).setdefault(EVENT, []).append(entry)
    return config


def dump(config: dict) -> str:
    return json.dumps(config, indent=2, ensure_ascii=False) + '\n'


def has_expected_shape(config: object) -> bool:
    if not isinstance(config, dict) or not isinstance(config.get('hooks', {}), dict):
        return False
    groups = config.get('hooks', {}).get(EVENT, [])
    return isinstance(groups, list) and all(
        isinstance(group, dict)
        and isinstance(group.get('hooks'), list)
        and all(isinstance(handler, dict) for handler in group['hooks'])
        for group in groups
    )


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding='utf-8') or '{}')
    except json.JSONDecodeError as exc:
        sys.exit(f'{path} is not valid JSON ({exc}). Nothing was changed.')
    if not has_expected_shape(config):
        sys.exit(f'{path} has an unexpected shape. Nothing was changed.')
    return config


def save(path: Path, config: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name(f'{path.name}.bak-{time.strftime("%Y%m%d-%H%M%S")}')
        shutil.copy2(path, backup)
        print(f'Backup: {backup}')
    path.write_text(dump(config), encoding='utf-8')
    print(f'Wrote {path}')


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description='Run stopslop after every agent edit. Previews unless --apply.'
    )
    parser.add_argument('--agent', choices=['claude', 'codex'], required=True)
    parser.add_argument('--scope', choices=['user', 'project', 'local'], default='user')
    parser.add_argument('--project', type=Path, default=Path.cwd())
    parser.add_argument('--uninstall', action='store_true')
    parser.add_argument('--apply', action='store_true')
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    project = args.project.resolve()
    path = config_path(args.agent, args.scope, project)
    before = load(path)
    if args.uninstall:
        after = without_hook(before)
    else:
        after = with_hook(before, hook_command(args.scope, project))
    if after == before:
        print(f'{path}: nothing to change.')
        return
    old = dump(before).splitlines(keepends=True) if path.exists() else []
    new = dump(after).splitlines(keepends=True)
    sys.stdout.writelines(difflib.unified_diff(old, new, str(path), str(path)))
    if not args.apply:
        print('\nPreview only. Run again with --apply to write it.')
        return
    save(path, after)
    if args.uninstall:
        return
    if args.agent == 'codex':
        print('Codex skips new hooks until you approve them: run /hooks in Codex.')
    if not shutil.which('stopslop'):
        print('stopslop is not installed, so the hook stays silent. Install it with:')
        print('  cargo install stopslop')


if __name__ == '__main__':
    main()
