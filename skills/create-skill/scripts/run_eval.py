#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "click",
#   "rich",
# ]
# ///
# Requires an authenticated `claude` CLI.

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import click
from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
)
from rich.table import Table

USAGE = """Run evals for a skill: with-skill vs baseline comparison."""

console = Console()

DEFAULT_MODEL = 'claude-haiku-5-5'
MAX_WORKERS = 4


def load_evals(skill_path: Path) -> dict:
    evals_file = skill_path / 'evals' / 'evals.json'
    if not evals_file.exists():
        msg = f'evals/evals.json not found in {skill_path}'
        raise FileNotFoundError(msg)
    return json.loads(evals_file.read_text(encoding='utf-8'))


def run_claude(
    prompt: str,
    model: str,
    cwd: Path,
) -> tuple[str, float]:
    # Project settings only: user skills would skew both.
    cmd = ['claude', '-p', prompt, '--model', model, '--output-format', 'text']
    cmd += ['--setting-sources', 'project']

    start = time.time()
    try:
        result = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            timeout=300,
            cwd=cwd,
        )
        duration = time.time() - start

        if result.returncode != 0:
            error_msg = result.stderr.strip() or 'Unknown error'
            return f'ERROR: claude -p failed: {error_msg}', duration

        return result.stdout.strip(), duration

    except subprocess.TimeoutExpired:
        return 'ERROR: claude -p timed out after 300s', time.time() - start
    except FileNotFoundError:
        return (
            'ERROR: claude CLI not found. Install from https://claude.ai/code',
            time.time() - start,
        )


def run_with_and_without_skill(
    prompt: str, skill_path: Path, model: str
) -> tuple[tuple[str, float], tuple[str, float]]:
    with tempfile.TemporaryDirectory() as tmp:
        with_skill, baseline = Path(tmp) / 'a', Path(tmp) / 'b'
        baseline.mkdir()
        # Without evals: the assertions would leak answers.
        shutil.copytree(
            skill_path,
            with_skill / '.claude' / 'skills' / skill_path.resolve().name,
            ignore=lambda folder, _: ['evals'] if Path(folder) == skill_path else [],
        )
        return run_claude(prompt, model, with_skill), run_claude(prompt, model, baseline)


def run_single_eval(
    eval_case: dict,
    skill_path: Path,
    model: str,
    results_dir: Path,
) -> dict:
    eval_id = eval_case['id']
    prompt = eval_case['prompt']
    eval_dir = results_dir / eval_id
    eval_dir.mkdir(parents=True, exist_ok=True)

    (
        (with_skill_output, with_skill_duration),
        (baseline_output, baseline_duration),
    ) = run_with_and_without_skill(prompt, skill_path, model)

    (eval_dir / 'with_skill.txt').write_text(with_skill_output, encoding='utf-8')
    (eval_dir / 'baseline.txt').write_text(baseline_output, encoding='utf-8')

    timing = {
        'eval_id': eval_id,
        'with_skill_duration_s': round(with_skill_duration, 2),
        'baseline_duration_s': round(baseline_duration, 2),
        'model': model,
    }
    (eval_dir / 'timing.json').write_text(json.dumps(timing, indent=2), encoding='utf-8')

    return {
        'eval_id': eval_id,
        'success': not any(
            output.startswith('ERROR') for output in (with_skill_output, baseline_output)
        ),
        'with_skill': with_skill_output,
        'baseline': baseline_output,
        'timing': timing,
    }


def run_all_evals(
    skill_path: Path,
    evals_data: dict,
    model: str,
    only_eval: str | None = None,
) -> list[dict]:
    results_dir = skill_path / 'evals' / 'results'
    results_dir.mkdir(parents=True, exist_ok=True)

    eval_cases = evals_data.get('evals', [])
    if only_eval:
        eval_cases = [e for e in eval_cases if e['id'] == only_eval]
        if not eval_cases:
            console.print(f'[red]Eval not found: {only_eval}[/red]')
            sys.exit(1)

    results: list[dict] = []

    with Progress(
        SpinnerColumn(),
        TextColumn('[progress.description]{task.description}'),
        BarColumn(),
        TaskProgressColumn(),
        console=console,
    ) as progress:
        task = progress.add_task('Running evals...', total=len(eval_cases))

        # Two claude calls each: limit parallelism.
        with ProcessPoolExecutor(
            max_workers=min(MAX_WORKERS, len(eval_cases))
        ) as executor:
            futures = {
                executor.submit(
                    run_single_eval, eval_case, skill_path, model, results_dir
                ): eval_case['id']
                for eval_case in eval_cases
            }

            for future in as_completed(futures):
                eval_id = futures[future]
                try:
                    result = future.result()
                    results.append(result)
                    status = '[green]✓[/green]' if result['success'] else '[red]✗[/red]'
                    progress.update(
                        task,
                        advance=1,
                        description=f'{status} {eval_id}',
                    )
                except Exception as e:  # noqa: BLE001
                    results.append(
                        {'eval_id': eval_id, 'success': False, 'error': str(e)}
                    )
                    progress.update(
                        task, advance=1, description=f'[red]✗ {eval_id}[/red]'
                    )

    return results


def print_summary(results: list[dict]) -> None:
    table = Table(title='Eval Run Summary', show_header=True)
    table.add_column('Eval ID', style='cyan')
    table.add_column('Status', justify='center')
    table.add_column('With-Skill (s)', justify='right')
    table.add_column('Baseline (s)', justify='right')

    for result in sorted(results, key=lambda r: r['eval_id']):
        status = '[green]OK[/green]' if result.get('success') else '[red]FAIL[/red]'
        timing = result.get('timing', {})
        ws_time = str(timing.get('with_skill_duration_s', '-'))
        bl_time = str(timing.get('baseline_duration_s', '-'))
        table.add_row(result['eval_id'], status, ws_time, bl_time)

    console.print(table)

    success_count = sum(1 for r in results if r.get('success'))
    console.print(
        f'\n[bold]Results:[/bold] {success_count}/{len(results)} evals ran successfully'
    )
    console.print('[dim]Next: run generate_report.py after grading is complete[/dim]')


@click.command(help=USAGE)
@click.argument('skill_path', type=click.Path(exists=True, path_type=Path))
@click.option('--eval', 'only_eval', default=None, help='Run only this eval ID')
@click.option('--model', default=DEFAULT_MODEL, help='Claude model to use')
def main(skill_path: Path, only_eval: str | None, model: str) -> None:
    console.print(f'[bold blue]Running evals for:[/bold blue] {skill_path.name}')

    try:
        evals_data = load_evals(skill_path)
    except FileNotFoundError as e:
        console.print(f'[red]{e}[/red]')
        sys.exit(1)

    skill_name = evals_data.get('skill', skill_path.name)
    eval_count = len(evals_data.get('evals', []))
    console.print(f'Skill: {skill_name} | Evals: {eval_count} | Model: {model}')
    console.print()

    results = run_all_evals(skill_path, evals_data, model, only_eval)
    print_summary(results)

    failed = [r for r in results if not r.get('success')]
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
