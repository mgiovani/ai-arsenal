#!/usr/bin/env python3
# ruff: noqa: T201 -- stdout is the hook protocol
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

# Claude Code swaps hook output over 10,000 characters for a file path.
MAX_CHARS = 9000
PATCHED_FILE = re.compile(
    r'^\*\*\* (?:Add File|Update File|Move to): (.+)$', re.MULTILINE
)
HEADER = (
    'stopslop findings in the file you just edited. Fix the ones your edit '
    'introduced and leave older ones alone. Do not add suppressions.\n'
)


def edited_files(payload: dict) -> list[Path]:
    tool_input = payload.get('tool_input') or {}
    if tool_input.get('file_path'):
        names = [tool_input['file_path']]
    else:
        names = PATCHED_FILE.findall(str(tool_input.get('command', '')))
    cwd = Path(payload.get('cwd') or '.')
    paths = [(cwd / name.strip()).resolve() for name in names]
    return [path for path in dict.fromkeys(paths) if path.is_file()]


def run(command: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)


def lint(path: Path) -> str:
    top = run(['git', 'rev-parse', '--show-toplevel'], path.parent)
    if top.returncode != 0:
        return ''
    root = Path(top.stdout.strip()).resolve()
    name = str(path.relative_to(root))
    not_ignored = 1
    if run(['git', 'check-ignore', '-q', '--', name], root).returncode != not_ignored:
        return ''
    result = run(['stopslop', '--', name], root)
    usage_or_config_error = 2
    if result.returncode == usage_or_config_error:
        return f'stopslop could not run: {result.stderr.strip()}\n'
    return result.stdout


def main() -> None:
    if not shutil.which('stopslop') or not shutil.which('git'):
        return
    os.environ['STOPSLOP_NO_UPDATE_CHECK'] = '1'
    findings = ''.join(lint(path) for path in edited_files(json.load(sys.stdin)))
    if not findings:
        return
    if len(findings) > MAX_CHARS:
        findings = findings[:MAX_CHARS] + '\n[cut: run stopslop on the file for the rest]'
    output = {'hookEventName': 'PostToolUse', 'additionalContext': HEADER + findings}
    print(json.dumps({'hookSpecificOutput': output}))


if __name__ == '__main__':
    main()
