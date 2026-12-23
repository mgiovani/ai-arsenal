import tempfile
import unittest
from pathlib import Path

from scripts.setup.models import ConflictResolution, InstallationConfig, InstallationItem
from scripts.setup.symlinks import (
    BackupManager,
    SymlinkManager,
)


class TestBackupManager(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config = InstallationConfig(repo_root=Path(self.temp_dir.name))
        self.backup_manager = BackupManager(self.config)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_create_backup_success(self) -> None:
        # Create test file
        test_file = Path(self.temp_dir.name) / 'test.md'
        test_file.write_text('Original content')

        backup_path = self.backup_manager.create_backup(test_file)

        assert backup_path is not None
        assert backup_path.exists()
        assert 'backup-' in backup_path.name
        assert backup_path.read_text() == 'Original content'

    def test_create_backup_nonexistent(self) -> None:
        nonexistent = Path(self.temp_dir.name) / 'nonexistent.md'
        backup_path = self.backup_manager.create_backup(nonexistent)

        assert backup_path is None


class TestSymlinkManager(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.repo_root = Path(self.temp_dir.name) / 'repo'
        self.claude_dir = Path(self.temp_dir.name) / 'claude'

        self.repo_root.mkdir()
        self.claude_dir.mkdir()

        # Create source file
        self.source_file = self.repo_root / 'test.md'
        self.source_file.write_text('Source content')

        self.config = InstallationConfig(
            repo_root=self.repo_root, claude_dir=self.claude_dir
        )
        self.symlink_manager = SymlinkManager(self.config)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_install_new_file(self) -> None:
        target_path = self.claude_dir / 'test.md'
        item = InstallationItem(
            source_path=self.source_file,
            target_path=target_path,
            category='test',
            name='test.md',
        )

        self.symlink_manager.install_files([item], {})

        assert target_path.is_symlink()
        assert target_path.resolve() == self.source_file.resolve()

    def test_install_with_backup_resolution(self) -> None:
        target_path = self.claude_dir / 'test.md'
        target_path.write_text('Existing content')

        item = InstallationItem(
            source_path=self.source_file,
            target_path=target_path,
            category='test',
            name='test.md',
            conflicts=True,
        )

        resolutions = {item: ConflictResolution.BACKUP}
        self.symlink_manager.install_files([item], resolutions)

        # Should be symlink now
        assert target_path.is_symlink()

        # Backup should exist
        backup_files = list(target_path.parent.glob('test.md.backup-*'))
        assert len(backup_files) == 1
        assert backup_files[0].read_text() == 'Existing content'

    def test_install_with_skip_resolution(self) -> None:
        target_path = self.claude_dir / 'test.md'
        target_path.write_text('Existing content')

        item = InstallationItem(
            source_path=self.source_file,
            target_path=target_path,
            category='test',
            name='test.md',
            conflicts=True,
        )

        resolutions = {item: ConflictResolution.SKIP}
        self.symlink_manager.install_files([item], resolutions)

        # Should still be original file
        assert not target_path.is_symlink()
        assert target_path.read_text() == 'Existing content'
