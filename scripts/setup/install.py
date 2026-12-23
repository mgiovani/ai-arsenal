#!/usr/bin/env python3

import logging
import subprocess
import sys
from pathlib import Path

import click
from rich.prompt import Confirm

from scripts.setup.models import ConflictResolution, InstallationConfig
from scripts.setup.symlinks import (
    ConflictManager,
    FileDiscovery,
    SymlinkManager,
    console,
)

USAGE = """Install Claude template configuration via individual file symlinks.

This command safely installs skills by creating
individual symlinks for each file. It detects conflicts, offers resolution
options, and maintains backups to ensure no data is lost.

Args:
    backup: Whether to backup existing files
    conflict_resolution: How to handle conflicts (skip/backup/overwrite/interactive)
    force: Skip confirmation prompts
    verbose: Enable detailed logging
    dry_run: Preview installation without making changes
"""
logger = logging.getLogger(__name__)


def check_uv_installation() -> None:
    try:
        subprocess.run(
            ['/usr/bin/env', 'uv', '--version'], capture_output=True, check=True
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        console.print('❌ [red]UV is required but not installed[/red]')
        console.print(
            '📦 [yellow]Install UV from: https://docs.astral.sh/uv/getting-started/installation/[/yellow]'
        )
        console.print(
            '⚡ [yellow]Quick install: '
            'curl -LsSf https://astral.sh/uv/install.sh | sh[/yellow]'
        )
        sys.exit(1)


def get_repo_root() -> Path:
    return Path(__file__).parent.parent.parent.resolve()


@click.command(help=USAGE)
@click.option(
    '--backup/--no-backup',
    default=True,
    help='Create backup of existing files before installation',
)
@click.option(
    '--conflict-resolution',
    type=click.Choice(['skip', 'backup', 'overwrite', 'interactive']),
    default='interactive',
    help='Strategy for handling file conflicts',
)
@click.option(
    '--force',
    is_flag=True,
    help='Force installation without confirmation prompts',
)
@click.option(
    '--verbose',
    is_flag=True,
    help='Enable verbose logging output',
)
@click.option(
    '--dry-run',
    is_flag=True,
    help='Show what would be installed without making changes',
)
def main(
    backup: bool, conflict_resolution: str, force: bool, verbose: bool, dry_run: bool
) -> None:
    if verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Check UV requirement first
    check_uv_installation()

    console.print('🚀 [bold blue]Claude Template Installation System[/bold blue]')
    if dry_run:
        console.print('🔍 [yellow]Dry run mode - no changes will be made[/yellow]')

    try:
        # Initialize configuration
        config = InstallationConfig(
            repo_root=get_repo_root(),
            backup_enabled=backup,
            force_install=force,
            conflict_resolution=ConflictResolution(conflict_resolution),
        )

        # Discover installable files
        discovery = FileDiscovery(config)
        all_items = discovery.discover_installable_files()

        if not all_items:
            console.print('i No installable files found in repository')
            return

        # Analyze conflicts
        conflict_manager = ConflictManager(config)
        conflicts = conflict_manager.analyze_conflicts(all_items)
        conflict_manager.display_conflict_summary(conflicts)

        # Get user confirmation for installation
        if not force and not dry_run:
            console.print('\n📍 Installation Details:')
            console.print(f'  • Target directory: {config.claude_dir}')
            console.print(f'  • Repository root: {config.repo_root}')
            console.print(f'  • Backup enabled: {backup}')
            console.print(f'  • Conflict resolution: {conflict_resolution}')

            if not Confirm.ask('\nProceed with installation?'):
                console.print('❌ Installation cancelled by user')
                sys.exit(0)

        # Resolve conflicts
        resolutions = {}
        if conflicts['existing_files'] and not dry_run:
            if config.conflict_resolution == ConflictResolution.INTERACTIVE:
                resolutions = conflict_manager.resolve_conflicts_interactive(
                    conflicts['existing_files']
                )
            else:
                # Apply consistent resolution strategy
                for item in conflicts['existing_files']:
                    resolutions[item] = config.conflict_resolution

        if dry_run:
            console.print('\n📋 [bold]Dry Run Summary[/bold]')
            console.print(
                f'  • {len(conflicts["new_files"])} new files would be installed'
            )
            console.print(
                f'  • {len(conflicts["existing_symlinks"])} symlinks would be updated'
            )
            console.print(
                f'  • {len(conflicts["existing_files"])} conflicts require resolution'
            )
            return

        # Install files
        symlink_manager = SymlinkManager(config)
        symlink_manager.install_files(all_items, resolutions)

        # Success message
        installed_count = len(
            [
                item
                for item in all_items
                if not item.conflicts or resolutions.get(item) != ConflictResolution.SKIP
            ]
        )

        console.print(
            '\n✅ [bold green]Installation completed successfully![/bold green]'
        )
        console.print(f'  • {installed_count} files installed')
        if resolutions:
            backup_count = len(
                [r for r in resolutions.values() if r == ConflictResolution.BACKUP]
            )
            if backup_count:
                console.print(f'  • {backup_count} files backed up')

        console.print('\n📋 Next Steps:')
        console.print('  1. Run `make configure` to customize your setup')
        console.print('  2. Restart Claude Code to load the new configuration')
        console.print('  3. Use skills from the cc-arsenal repository')

        # Ask about statusline installation
        console.print('\n🎨 [bold yellow]Enhanced Statusline Available[/bold yellow]')
        console.print('Would you like to install the enhanced statusline with:')
        console.print('  • Model info and git status')
        console.print('  • Daily usage tracking')
        console.print('  • 5-hour window countdown')
        console.print('  • Configurable components')

        if not force and Confirm.ask('\nInstall enhanced statusline?', default=True):
            try:
                console.print('🚀 [blue]Installing and configuring statusline...[/blue]')
                result = subprocess.run(
                    ['/usr/bin/make', 'force-install-statusline'],
                    check=False,
                    cwd=get_repo_root(),
                    capture_output=True,
                    text=True,
                )
                if result.returncode == 0:
                    console.print(
                        '✅ [bold green]Statusline fully configured![/bold green]'
                    )
                    console.print('\n🎉 [blue]Ready to use:[/blue]')
                    console.print('  • Statusline is automatically active in Claude Code')
                    console.print('  • No manual configuration needed')
                    console.print('  • Just restart Claude Code to see it!')
                    console.print('\n💡 [dim]Files created:[/dim]')
                    console.print('  • Settings: ~/.claude/settings.json')
                    console.print(
                        '  • Config: ~/.claude/cc-arsenal/statusline_config.json'
                    )
                    console.print(
                        '  • Usage data: ~/.claude/cc-arsenal/usage_tracking.json'
                    )
                else:
                    console.print(
                        f'⚠️  [yellow]Statusline installation had issues:[/yellow] '
                        f'{result.stderr}'
                    )
                    console.print('You can try again with: make install-statusline')
            except (subprocess.CalledProcessError, OSError) as e:
                console.print(
                    f'⚠️  [yellow]Could not install statusline automatically:[/yellow] {e}'
                )
                console.print('You can install it manually with: make install-statusline')
        else:
            console.print('⏭️  [yellow]Statusline installation skipped[/yellow]')
            console.print('You can install it later with: make install-statusline')

        # Ask about claude-hi setup
        console.print('\n🕐 [bold yellow]Claude Hi Scheduler Available[/bold yellow]')
        console.print(
            'Replace your cron workarounds with smart Claude session scheduling!'
        )
        console.print('Features:')
        console.print(
            "  • Automatically trigger Claude's 5-hour windows at optimal times"
        )
        console.print('  • Strategic timing for maximum token availability')
        console.print('  • Multiple work patterns (early bird, night owl, heavy user)')
        console.print('  • Clean management via Makefile commands')

        if not force and Confirm.ask('\nSet up Claude Hi Scheduler?', default=True):
            try:
                console.print('🚀 [blue]Setting up Claude Hi Scheduler...[/blue]')

                result = subprocess.run(
                    ['/usr/bin/make', 'claude-hi-standard'],
                    check=False,
                    cwd=get_repo_root(),
                    capture_output=True,
                    text=True,
                )

                if result.returncode == 0:
                    console.print(
                        '✅ [bold green]Claude Hi Scheduler configured![/bold green]'
                    )
                    console.print('\n🎉 [blue]Ready to use:[/blue]')
                    console.print("  • Automatic 'hi' messages at your scheduled times")
                    console.print('  • Check status: make claude-hi-status')
                    console.print('  • Modify schedule: make claude-hi-setup')
                    console.print('  • Send now: make claude-hi-now')
                else:
                    console.print(
                        f'⚠️  [yellow]Claude Hi setup had issues:[/yellow] {result.stderr}'
                    )
                    console.print('You can set up manually with: make claude-hi-setup')

            except (subprocess.CalledProcessError, OSError) as e:
                console.print(
                    f'⚠️  [yellow]Could not set up Claude Hi automatically:[/yellow] {e}'
                )
                console.print('You can set up manually with: make claude-hi-setup')
        else:
            console.print('⏭️  [yellow]Claude Hi setup skipped[/yellow]')
            console.print('You can set up later with: make claude-hi-setup')

        logger.info('Claude template installation completed successfully')

    except (RuntimeError, OSError, KeyboardInterrupt) as e:
        console.print(f'❌ [bold red]Installation failed:[/bold red] {e}')
        logger.error('Installation failed: %s', e)
        sys.exit(1)


if __name__ == '__main__':
    main()
