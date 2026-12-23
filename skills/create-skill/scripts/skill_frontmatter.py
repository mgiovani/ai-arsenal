#!/usr/bin/env python3

import re


def _extract_frontmatter(content: str) -> tuple[str, str | None]:
    if not content.startswith('---'):
        return '', 'No YAML frontmatter found (file must start with ---)'

    match = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if not match:
        return '', 'Invalid frontmatter format (missing closing ---)'

    return match.group(1), None


def _parse_yaml_frontmatter(frontmatter_str: str) -> tuple[dict, str | None]:
    try:
        import yaml  # noqa: PLC0415

        result = yaml.safe_load(frontmatter_str)
        if result is None:
            return {}, None
        if not isinstance(result, dict):
            return {}, 'Frontmatter must be a YAML mapping'
        return result, None
    except ImportError:
        # Fallback: simple regex parsing without yaml module
        return _parse_yaml_simple(frontmatter_str), None
    except Exception as e:  # noqa: BLE001
        return {}, f'YAML parse error: {e}'


def _parse_yaml_simple(frontmatter_str: str) -> dict:
    # Fallback for when yaml isn't installed.
    result: dict = {}
    lines = frontmatter_str.split('\n')
    i = 0
    while i < len(lines):
        line = lines[i]
        # Match top-level keys (no leading spaces)
        match = re.match(r'^([a-zA-Z0-9_-]+):\s*(.*)', line)
        if match:
            key = match.group(1)
            value = match.group(2).strip()
            # Handle multiline block scalars
            if value in ('|', '>', '|-', '>-', '|+', '>+'):
                block_lines = []
                i += 1
                while i < len(lines) and (lines[i].startswith('  ') or lines[i] == ''):
                    block_lines.append(lines[i])
                    i += 1
                result[key] = '\n'.join(block_lines).strip()
                continue
            result[key] = value
        i += 1
    return result
