#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# ///
# Secret-free output: the LLM reads only it.

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from optimize_ai_setup.cli import main

if __name__ == '__main__':
    sys.exit(main())
