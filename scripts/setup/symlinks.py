import logging
import shutil
import time
from collections import defaultdict
from pathlib import Path

from rich.console import Console
from rich.logging import RichHandler
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.prompt import Prompt
from rich.table import Table

from scripts.setup.models import ConflictResolution, InstallationConfig, InstallationItem

# Configure rich console and logging
console = Console()
logging.basicConfig(
    level=logging.INFO,
    format='%(message)s',
    datefmt='[%X]',
    handlers=[RichHandler(console=console, rich_tracebacks=True)],
)
logger = logging.getLogger(__name__)


class FileDiscovery:
    def __init__(self, config: InstallationConfig) -> None:
        self.config = config

    def discover_installable_files(self) -> list[InstallationItem]:
        items = []

        for directory in self.config.required_dirs:
            source_dir = self.config.repo_root / directory
            if not source_dir.exists():
                continue

            # Recursively find all .md and .py files
            for source_file in source_dir.rglob('*'):
                if source_file.is_file() and source_file.suffix in {'.md', '.py'}:
                    # Calculate relative path from source directory
                    relative_path = source_file.relative_to(source_dir)
                    target_path = self.config.claude_dir / directory / relative_path

                    item = InstallationItem(
                        source_path=source_file,
                        target_path=target_path,
                        category=directory,
                        name=str(relative_path),
                    )

                    # Check for conflicts
                    if target_path.exists():
                        item.conflicts = True
                        item.existing_is_symlink = target_path.is_symlink()

                    items.append(item)

        return items


class ConflictManager:
    def __init__(self, config: InstallationConfig) -> None:
        self.config = config

    def analyze_conflicts(
        self, items: list[InstallationItem]
    ) -> dict[str, list[InstallationItem]]:
        conflicts: dict[str, list[InstallationItem]] = {
            'new_files': [],
            'existing_files': [],
            'existing_symlinks': [],
        }

        for item in items:
            if not item.conflicts:
                conflicts['new_files'].append(item)
            elif item.existing_is_symlink:
                conflicts['existing_symlinks'].append(item)
            else:
                conflicts['existing_files'].append(item)

        return conflicts

    def display_conflict_summary(
        self, conflicts: dict[str, list[InstallationItem]]
    ) -> None:
        table = Table(title='Installation Analysis')
        table.add_column('Status', style='bold')
        table.add_column('Count', justify='right')
        table.add_column('Files', style='dim')

        table.add_row(
            '✅ New Files',
            str(len(conflicts['new_files'])),
            f'{len(conflicts["new_files"])} files will be installed',
        )

        if conflicts['existing_files']:
            table.add_row(
                '⚠️ Conflicts',
                str(len(conflicts['existing_files'])),
                'Files that already exist (not symlinks)',
            )

        if conflicts['existing_symlinks']:
            table.add_row(
                '🔄 Updates',
                str(len(conflicts['existing_symlinks'])),
                'Existing symlinks that will be updated',
            )

        console.print(table)

    def resolve_conflicts_interactive(
        self, conflicted_items: list[InstallationItem]
    ) -> dict[InstallationItem, ConflictResolution]:
        resolutions: dict[InstallationItem, ConflictResolution] = {}

        if not conflicted_items:
            return resolutions

        console.print('\n🔍 [bold]Conflict Resolution Required[/bold]')

        # Group conflicts by category for easier review
        by_category: defaultdict[str, list[InstallationItem]] = defaultdict(list)
        for item in conflicted_items:
            by_category[item.category].append(item)

        for category, items in by_category.items():
            console.print(f'\n📁 [bold cyan]{category.title()}[/bold cyan]')

            for item in items:
                console.print(f'  🔸 {item.name}')

                if item.existing_is_symlink:
                    console.print('    (existing symlink will be updated)')
                    resolutions[item] = ConflictResolution.OVERWRITE
                else:
                    choice = Prompt.ask(
                        '    Action',
                        choices=['skip', 'backup', 'overwrite'],
                        default='backup',
                    )
                    resolutions[item] = ConflictResolution(choice)

        return resolutions


class BackupManager:
    def __init__(self, config: InstallationConfig) -> None:
        self.config = config

    def create_backup(self, file_path: Path) -> Path | None:
        if not file_path.exists():
            return None

        timestamp = int(time.time())
        backup_path = file_path.parent / f'{file_path.name}.backup-{timestamp}'

        try:
            shutil.copy2(file_path, backup_path)
            logger.info('Backed up: %s to %s', file_path.name, backup_path.name)
            return backup_path
        except Exception as e:
            msg = f'Failed to create backup of {file_path}: {e}'
            raise RuntimeError(msg) from e


class SymlinkManager:
    def __init__(self, config: InstallationConfig) -> None:
        self.config = config
        self._created_links: list[Path] = []
        self._backups_created: list[tuple[Path, Path]] = []

    def install_files(
        self,
        items: list[InstallationItem],
        resolutions: dict[InstallationItem, ConflictResolution],
    ) -> None:
        backup_manager = BackupManager(self.config)

        # Filter items to actually install
        to_install = []
        for item in items:
            if item.conflicts:
                resolution = resolutions.get(item, ConflictResolution.SKIP)
                if resolution == ConflictResolution.SKIP:
                    continue
            to_install.append(item)

        if not to_install:
            console.print('i No files to install')
            return

        try:
            with Progress(
                SpinnerColumn(),
                TextColumn('[progress.description]{task.description}'),
                BarColumn(),
                TextColumn('[progress.percentage]{task.percentage:>3.0f}%'),
                console=console,
            ) as progress:
                task = progress.add_task('Installing files...', total=len(to_install))

                for item in to_install:
                    self._install_single_file(item, resolutions, backup_manager)
                    progress.update(task, advance=1)

        except Exception:
            logger.error('Installation failed, rolling back changes')
            self._rollback_installation()
            raise

    def _install_single_file(
        self,
        item: InstallationItem,
        resolutions: dict[InstallationItem, ConflictResolution],
        backup_manager: BackupManager,
    ) -> None:
        # Ensure target directory exists
        item.target_path.parent.mkdir(parents=True, exist_ok=True)

        # Handle existing file
        if item.target_path.exists():
            resolution = resolutions.get(item, ConflictResolution.SKIP)

            if resolution == ConflictResolution.BACKUP:
                backup_path = backup_manager.create_backup(item.target_path)
                if backup_path:
                    self._backups_created.append((item.target_path, backup_path))
            elif resolution == ConflictResolution.SKIP:
                return

            # Remove existing file/symlink
            item.target_path.unlink()

        # Create symlink
        try:
            item.target_path.symlink_to(item.source_path)
            self._created_links.append(item.target_path)
            logger.debug('Linked: %s', item.name)
        except OSError as e:
            msg = f'Failed to symlink {item.target_path} to {item.source_path}: {e}'
            raise RuntimeError(msg) from e

    def _rollback_installation(self) -> None:
        # Remove created symlinks
        for link_path in reversed(self._created_links):
            try:
                if link_path.is_symlink():
                    link_path.unlink()
                    logger.info('Removed symlink during rollback: %s', link_path)
            except OSError as e:
                logger.warning('Failed to remove symlink %s: %s', link_path, e)

        # Restore backups
        for original_path, backup_path in reversed(self._backups_created):
            try:
                if backup_path.exists():
                    shutil.copy2(backup_path, original_path)
                    logger.info('Restored backup: %s', original_path)
            except OSError as e:
                logger.warning('Failed to restore backup %s: %s', backup_path, e)
