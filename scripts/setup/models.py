from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator


class ConflictResolution(str, Enum):
    SKIP = 'skip'
    BACKUP = 'backup'
    OVERWRITE = 'overwrite'
    INTERACTIVE = 'interactive'


class InstallationItem(BaseModel):
    source_path: Path
    target_path: Path
    category: str
    name: str
    conflicts: bool = False
    existing_is_symlink: bool = False

    def __hash__(self) -> int:
        return hash(
            (str(self.source_path), str(self.target_path), self.category, self.name)
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, InstallationItem):
            return False
        return (
            self.source_path == other.source_path
            and self.target_path == other.target_path
            and self.category == other.category
            and self.name == other.name
        )


class InstallationConfig(BaseModel):
    claude_dir: Path = Field(default_factory=lambda: Path.home() / '.claude')
    repo_root: Path = Field(...)
    backup_enabled: bool = Field(default=True)
    force_install: bool = Field(default=False)
    conflict_resolution: ConflictResolution = Field(
        default=ConflictResolution.INTERACTIVE
    )
    required_dirs: list[str] = Field(default=['skills'])

    @field_validator('repo_root')
    @classmethod
    def validate_repo_root(cls, v: Path) -> Path:
        if not v.exists():
            msg = f'Repository root does not exist: {v}'
            raise ValueError(msg)
        return v

    @field_validator('claude_dir')
    @classmethod
    def validate_claude_dir(cls, v: Path) -> Path:
        return v.expanduser().resolve()
