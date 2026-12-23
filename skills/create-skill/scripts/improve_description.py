#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "click",
#   "pyyaml",
#   "rich",
# ]
# ///
# Requires an authenticated `claude` CLI.

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

import click
import yaml
from description_prompts import (
    TRAIN_RATIO,
    generate_queries,
    improve_description,
    test_description,
)
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

USAGE = """Optimize a skill description for model-invoked triggering accuracy."""

console = Console()
MAX_ITERATIONS = 5
TRAIN_ACCURACY_PERFECT = 1.0
TRAIN_ACCURACY_GOOD = 0.8


def load_skill_description(skill_path: Path) -> tuple[str, str]:
    skill_md = skill_path / 'SKILL.md'
    if not skill_md.exists():
        msg = f'SKILL.md not found in {skill_path}'
        raise FileNotFoundError(msg)

    content = skill_md.read_text(encoding='utf-8')
    match = re.match(r'^---\n(.*?)\n---', content, re.DOTALL)
    if not match:
        msg = 'No valid frontmatter found in SKILL.md'
        raise ValueError(msg)

    frontmatter_str = match.group(1)
    frontmatter = yaml.safe_load(frontmatter_str)
    description = frontmatter.get('description', '')
    if not description:
        msg = "No 'description' field in frontmatter"
        raise ValueError(msg)

    return str(description).strip('"\''), frontmatter_str


def save_skill_description(skill_path: Path, new_description: str) -> None:
    skill_md = skill_path / 'SKILL.md'
    content = skill_md.read_text(encoding='utf-8')

    new_content = re.sub(
        r'(^---\n.*?)(description:\s*"[^"]*"|description:\s*\'[^\']*\'|description:\s*[^\n]+)',
        lambda m: m.group(1) + f'description: "{new_description}"',
        content,
        count=1,
        flags=re.DOTALL,
    )

    skill_md.write_text(new_content, encoding='utf-8')


def split_train_test(
    should_trigger: list[str],
    should_not_trigger: list[str],
    seed: int = 42,
) -> tuple[list[tuple[str, bool]], list[tuple[str, bool]]]:
    rng = random.Random(seed)  # noqa: S311 — not cryptographic, used for train/test split

    # Shuffle each class independently
    trigger_shuffled = should_trigger[:]
    rng.shuffle(trigger_shuffled)
    not_trigger_shuffled = should_not_trigger[:]
    rng.shuffle(not_trigger_shuffled)

    trigger_split = int(len(trigger_shuffled) * TRAIN_RATIO)
    not_trigger_split = int(len(not_trigger_shuffled) * TRAIN_RATIO)

    train = [(q, True) for q in trigger_shuffled[:trigger_split]] + [
        (q, False) for q in not_trigger_shuffled[:not_trigger_split]
    ]
    test = [(q, True) for q in trigger_shuffled[trigger_split:]] + [
        (q, False) for q in not_trigger_shuffled[not_trigger_split:]
    ]

    rng.shuffle(train)
    rng.shuffle(test)

    return train, test


def print_iteration_results(
    iteration: int,
    description: str,
    train_accuracy: float,
    failures: list[dict],
) -> None:
    failure_count = sum(1 for f in failures if not f.get('correct'))
    console.print(
        f'\n[bold]Iteration {iteration}[/bold] | '
        f'Train accuracy: [{"green" if train_accuracy >= TRAIN_ACCURACY_GOOD else "yellow"}]'
        f'{train_accuracy:.0%}[/{"green" if train_accuracy >= TRAIN_ACCURACY_GOOD else "yellow"}] | '
        f'Failures: {failure_count}'
    )
    console.print(f'[dim]Description ({len(description)} chars):[/dim]')
    console.print(Panel(description, border_style='dim'))


def save_benchmark(skill_path: Path, benchmark_data: dict) -> None:
    from datetime import UTC, datetime  # noqa: PLC0415

    benchmark_file = skill_path / 'evals' / 'benchmark.json'

    existing: list[dict] = []
    if benchmark_file.exists():
        try:
            existing = json.loads(benchmark_file.read_text())
        except (json.JSONDecodeError, ValueError):
            existing = []

    entry = {
        **benchmark_data,
        'timestamp': datetime.now(UTC).isoformat(),
    }
    existing.append(entry)

    benchmark_file.parent.mkdir(parents=True, exist_ok=True)
    benchmark_file.write_text(json.dumps(existing, indent=2), encoding='utf-8')


@click.command(help=USAGE)
@click.argument('skill_path', type=click.Path(exists=True, path_type=Path))
@click.option('--iterations', default=MAX_ITERATIONS, help='Max improvement iterations')
@click.option('--model', default='claude-haiku-5-5', help='Claude model to use')
@click.option('--dry-run', is_flag=True, help='Run without saving changes')
@click.option('--seed', default=42, help='Random seed for train/test split')
def main(
    skill_path: Path,
    iterations: int,
    model: str,
    dry_run: bool,
    seed: int,
) -> None:
    console.print(f'[bold blue]Description Optimizer:[/bold blue] {skill_path.name}')

    try:
        current_description, _ = load_skill_description(skill_path)
    except (FileNotFoundError, ValueError) as e:
        console.print(f'[red]{e}[/red]')
        sys.exit(1)

    console.print(f'Current description ({len(current_description)} chars):')
    console.print(Panel(current_description, border_style='dim'))
    console.print()

    console.print('[bold]Step 1:[/bold] Generating trigger queries...')
    try:
        should_trigger, should_not_trigger = generate_queries(
            skill_path, current_description, model
        )
    except (RuntimeError, ValueError) as e:
        console.print(f'[red]Failed to generate queries: {e}[/red]')
        sys.exit(1)

    console.print(
        f'Generated {len(should_trigger)} trigger queries, '
        f'{len(should_not_trigger)} negative queries'
    )

    # Step 2: Split train/test
    train_set, test_set = split_train_test(should_trigger, should_not_trigger, seed)
    console.print(f'Split: {len(train_set)} train, {len(test_set)} test')
    console.print()

    # Step 3: Iterate and improve
    best_description = current_description
    best_train_score = 0.0
    iteration_history = []

    for i in range(1, iterations + 1):
        console.print(
            f'[bold]Step 2/3 Iteration {i}/{iterations}:[/bold] Testing description...'
        )

        train_accuracy, train_results = test_description(
            current_description, train_set, model
        )

        print_iteration_results(i, current_description, train_accuracy, train_results)

        if train_accuracy > best_train_score:
            best_train_score = train_accuracy
            best_description = current_description

        iteration_history.append(
            {
                'iteration': i,
                'description': current_description,
                'train_accuracy': train_accuracy,
            }
        )

        if train_accuracy >= TRAIN_ACCURACY_PERFECT:
            console.print('[green]Perfect train accuracy — stopping early[/green]')
            break

        # Improve for next iteration
        failures = [r for r in train_results if not r.get('correct')]
        if not failures:
            break

        console.print('Generating improved description...')
        try:
            current_description = improve_description(
                current_description, train_results, model
            )
        except RuntimeError as e:
            console.print(f'[yellow]Warning: Could not improve description: {e}[/yellow]')
            break

    console.print('\n[bold]Step 4:[/bold] Validating best description on test set...')
    test_accuracy, test_results = test_description(best_description, test_set, model)

    # Print final results
    table = Table(title='Optimization Results', header_style='bold')
    table.add_column('Metric', style='cyan')
    table.add_column('Value', justify='right')

    table.add_row('Best Train Accuracy', f'{best_train_score:.0%}')
    table.add_row('Test Set Accuracy', f'{test_accuracy:.0%}')
    table.add_row('Description Length', f'{len(best_description)} chars')
    table.add_row('Iterations Run', str(len(iteration_history)))

    console.print(table)
    console.print()
    console.print('[bold]Optimized Description:[/bold]')
    console.print(Panel(best_description, border_style='green'))

    save_benchmark(
        skill_path,
        {
            'best_train_accuracy': best_train_score,
            'test_accuracy': test_accuracy,
            'iterations': len(iteration_history),
            'description_length': len(best_description),
            'description_version': best_description[:100] + '...',
        },
    )

    # Save description if improved
    if not dry_run and best_description != (load_skill_description(skill_path)[0]):
        save_skill_description(skill_path, best_description)
        console.print('[green]Saved improved description to SKILL.md[/green]')
    elif dry_run:
        console.print('[dim]Dry run — no changes saved[/dim]')
    else:
        console.print('[dim]Description unchanged[/dim]')


if __name__ == '__main__':
    main()
