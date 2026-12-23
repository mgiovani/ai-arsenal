import os
import re
from pathlib import Path
from typing import Any

from anything_to_skill.core.models import Unit

_FRAME = re.compile(r'\]\(assets/frames/([^)\s]+)\)')
_FRAME_NAME = re.compile(r'(.+)-(\d+)\.png$')


def _frame_target(name: str, slugs: dict[str, str]) -> str:
    m = _FRAME_NAME.match(name)
    if not m or m.group(1) not in slugs:
        return name
    minutes, seconds = divmod(int(m.group(2)), 60)
    return f'{slugs[m.group(1)]}/{minutes:02d}-{seconds:02d}.png'


def _frame_slugs(plan: dict[str, Any], units: dict[int, Unit]) -> dict[str, str]:
    return {
        str(units[int(uid)].meta['video_id']): slug
        for uid, slug in plan.get('videos', {}).items()
        if int(uid) in units and units[int(uid)].meta.get('video_id')
    }


def _relink_frames(text: str, rel: str, slugs: dict[str, str]) -> str:
    # ingest writes root-relative links under old names
    prefix = os.path.relpath('assets/frames', str(Path(rel).parent))
    return _FRAME.sub(lambda m: f']({prefix}/{_frame_target(m.group(1), slugs)})', text)
