import importlib.util
import sys
from pathlib import Path
from types import ModuleType

MODULE_PATH = (
    Path(__file__).resolve().parents[2] / 'skills' / 'render' / 'scripts' / 'assemble.py'
)


# assemble.py imports its siblings by name.
sys.path.insert(0, str(MODULE_PATH.parent))


def _load_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location('assemble', MODULE_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


assemble = _load_module()


def _wrap_style(css: str) -> str:
    return f'<html><head><style>{css}</style></head><body></body></html>'
