import argparse
import json
from pathlib import Path

from anything_to_skill.core.workspace import Workspace


def _workspace_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument('--slug', help='workspace name; optional when only one exists')
    parser.add_argument(
        '--base', type=Path, help='workspaces dir (default ./.cc-arsenal/a2s)'
    )


def _find(args: argparse.Namespace) -> Workspace:
    return Workspace.find(args.slug, args.base)


def _emit(data: object, as_json: bool, text: str) -> None:
    print(json.dumps(data, indent=2) if as_json else text)
