import json
from pathlib import Path

from anything_to_skill.core.workspace import Workspace


def _read_authored(ws: Workspace) -> dict[str, str]:
    out: dict[str, str] = {}
    root = ws.authored_dir
    if (root / 'SKILL.md').exists():
        out['SKILL.md'] = (root / 'SKILL.md').read_text('utf-8')
    if (root / 'best-practices.md').exists():
        out['references/best-practices.md'] = (root / 'best-practices.md').read_text(
            'utf-8'
        )
    for path in sorted((root / 'examples').glob('*.md')):
        out[f'references/examples/{path.name}'] = path.read_text('utf-8')
    return out


def _put(stage: Path, rel: str, text: str) -> None:
    dest = (stage / rel).resolve()
    if not dest.is_relative_to(stage.resolve()):
        raise ValueError(f'path escapes the skill directory: {rel}')
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding='utf-8')


def _check_json(path: Path) -> str:
    text = path.read_text('utf-8')
    json.loads(text)
    return text
