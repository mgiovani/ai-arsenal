#!/usr/bin/env python3
# ruff: noqa: T201 -- prints are the UI of this tool
import argparse
import copy
import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path

HOOK_SCRIPT = Path(__file__).resolve().with_name('lint_edit.py')
MARKER = 'stopslop/scripts/lint_edit.py'
EVENT = 'PostToolUse'
MATCHER = 'Edit|Write'


def user_config_dir(agent: str) -> Path:
    if agent == 'codex':
        return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    return Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')


def config_path(agent: str, scope: str, project: Path) -> Path:
    name = 'hooks.json' if agent == 'codex' else 'settings.json'
    if scope == 'user':
        return user_config_dir(agent) / name
    if scope == 'local':
        if agent == 'codex':
            sys.exit('Codex has no local scope: use --scope user or project.')
        name = 'settings.local.json'
    path = project / f'.{agent}' / name
    if not path.resolve().is_relative_to(project):
        sys.exit(f'{path} links outside {project}. Nothing was changed.')
    return path


def hook_command(scope: str, project: Path) -> str:
    script = shlex.quote(str(HOOK_SCRIPT))
    if scope == 'project':
        if not (project / '.git').exists():
            sys.exit(f'{project} is not the root of a git repository.')
        if not HOOK_SCRIPT.is_relative_to(project):
            sys.exit(
                f'{HOOK_SCRIPT} is outside {project}, so teammates would not have it. '
                'Install the skill in the project first, or use --scope user.'
            )
        relative = shlex.quote(str(HOOK_SCRIPT.relative_to(project)))
        script = f'"$(git rev-parse --show-toplevel 2>/dev/null)"/{relative}'
    # python3 exits 2 on a missing script, which agents read as a blocked edit.
    return (
        f's={script}; command -v stopslop >/dev/null && command -v python3 >/dev/null '
        '&& [ -f "$s" ] || exit 0; python3 "$s"'
    )


def is_ours(handler: dict) -> bool:
    return MARKER in str(handler.get('command', ''))


def installed_commands(config: dict) -> list[str]:
    groups = config.get('hooks', {}).get(EVENT, [])
    return [h['command'] for g in groups for h in g['hooks'] if is_ours(h)]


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
    config = without_hook(config)
    handler = {'type': 'command', 'command': command, 'timeout': 15}
    entry = {'matcher': MATCHER, 'hooks': [handler]}
    config.setdefault('hooks', {}).setdefault(EVENT, []).append(entry)
    return config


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
    config = json.loads(path.read_text(encoding='utf-8') or '{}')
    if not has_expected_shape(config):
        raise ValueError('unexpected shape')
    return config


def save(path: Path, config: dict, backup_dir: Path) -> None:
    content = (json.dumps(config, indent=2, ensure_ascii=False) + '\n').encode()
    target = path.resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f'{target.name}.tmp-{os.getpid()}')
    if target.exists():
        # Not beside a project's config, where git could pick up its secrets.
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f'{path.name}.bak-{time.time_ns()}'
        shutil.copy2(target, backup)
        print(f'Backup: {backup}')
        shutil.copy2(target, temporary)
    try:
        temporary.write_bytes(content)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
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


def update(path: Path, args: argparse.Namespace, project: Path) -> None:
    before = load(path)
    old = installed_commands(before)
    new = [] if args.uninstall else [hook_command(args.scope, project)]
    if old == new:
        print(f'{path}: nothing to change.')
        return
    print(f'{path}, {EVENT} hooks matching {MATCHER}:')
    for command in old:
        print(f'- {command}')
    for command in new:
        print(f'+ {command}')
    print('Every other setting and hook stays.')
    if not args.apply:
        print('\nPreview only. Run again with --apply to write it.')
        return
    after = with_hook(before, new[0]) if new else without_hook(before)
    save(path, after, user_config_dir(args.agent))
    if new and args.agent == 'codex':
        print('Codex skips new hooks until you approve them: run /hooks in Codex.')


def main() -> None:
    args = parse_args()
    project = args.project.resolve()
    path = config_path(args.agent, args.scope, project)
    try:
        update(path, args, project)
    except (OSError, ValueError) as exc:
        sys.exit(f'{path}: {exc}. Nothing was changed.')


if __name__ == '__main__':
    main()
