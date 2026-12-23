#!/usr/bin/env python3

from __future__ import annotations

import json
import re
import subprocess
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

MAX_DESCRIPTION_LENGTH = 1024
TRAIN_RATIO = 0.6
QUERIES_PER_CLASS = 10


def generate_queries(
    _skill_path: Path,
    description: str,
    model: str = 'claude-haiku-5-5',
) -> tuple[list[str], list[str]]:
    prompt = f"""Given this skill description:

"{description}"

Generate exactly {QUERIES_PER_CLASS} queries that should activate this skill (trigger queries)
and exactly {QUERIES_PER_CLASS} queries that should NOT activate it (negative queries).

Requirements for trigger queries:
- Natural phrasings a real user would type
- Vary the wording significantly (don't just repeat the description)
- Cover different ways to express the same intent

Requirements for negative queries:
- Related topic but clearly out of scope for this skill
- Should feel plausible as adjacent requests
- Must not be the skill's core use case

Return ONLY valid JSON in this format:
{{"should_trigger": ["query1", "query2", ...], "should_not_trigger": ["query1", "query2", ...]}}
"""

    result = subprocess.run(
        ['claude', '-p', prompt, '--model', model, '--output-format', 'text'],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )

    if result.returncode != 0:
        msg = f'Failed to generate queries: {result.stderr}'
        raise RuntimeError(msg)

    output = result.stdout.strip()

    # Extract JSON from output
    json_match = re.search(r'\{.*\}', output, re.DOTALL)
    if not json_match:
        msg = f'Could not extract JSON from claude output: {output[:200]}'
        raise ValueError(msg)

    data = json.loads(json_match.group())
    return data.get('should_trigger', []), data.get('should_not_trigger', [])


def test_description(
    description: str,
    query_set: list[tuple[str, bool]],
    model: str = 'claude-haiku-5-5',  # noqa: PT028
) -> tuple[float, list[dict]]:
    correct = 0
    per_query: list[dict] = []

    # Extract key concepts from description for detection
    desc_keywords = re.findall(r'\b[a-zA-Z]{4,}\b', description.lower())
    desc_keywords = list(set(desc_keywords[:10]))  # Top 10 unique keywords

    for query, should_trigger in query_set:
        test_prompt = f"""Given this skill description: "{description}"

Would this skill be appropriate to use for the following user request?
Respond with only YES or NO.

User request: "{query}"
"""
        result = subprocess.run(
            ['claude', '-p', test_prompt, '--model', model, '--output-format', 'text'],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            per_query.append(
                {
                    'query': query,
                    'should_trigger': should_trigger,
                    'actual_trigger': None,
                    'correct': False,
                    'error': result.stderr.strip(),
                }
            )
            continue

        output = result.stdout.strip().upper()
        actual_trigger = 'YES' in output

        is_correct = actual_trigger == should_trigger
        if is_correct:
            correct += 1

        per_query.append(
            {
                'query': query,
                'should_trigger': should_trigger,
                'actual_trigger': actual_trigger,
                'correct': is_correct,
            }
        )

    accuracy = correct / len(query_set) if query_set else 0
    return accuracy, per_query


def improve_description(
    current_description: str,
    failures: list[dict],
    model: str = 'claude-haiku-5-5',
) -> str:
    failed_should_trigger = [
        f['query'] for f in failures if f['should_trigger'] and not f.get('correct')
    ]
    failed_should_not_trigger = [
        f['query'] for f in failures if not f['should_trigger'] and not f.get('correct')
    ]

    prompt = f"""Current skill description:
{current_description}

This description was tested against trigger queries. Here are the failures:

Queries that SHOULD trigger the skill but DIDN'T (undertriggering):
{json.dumps(failed_should_trigger, indent=2) if failed_should_trigger else 'None'}

Queries that should NOT trigger the skill but DID (false positives):
{json.dumps(failed_should_not_trigger, indent=2) if failed_should_not_trigger else 'None'}

Write an improved description that:
1. Covers the missed trigger phrasings (fix undertriggering)
2. Is more specific to avoid false positives
3. Stays under {MAX_DESCRIPTION_LENGTH} characters
4. Is assertive and specific (not vague)
5. Covers multiple ways users express the same intent

Return ONLY the new description text. No explanation, no quotes, just the description.
"""

    result = subprocess.run(
        ['claude', '-p', prompt, '--model', model, '--output-format', 'text'],
        check=False,
        capture_output=True,
        text=True,
        timeout=120,
    )

    if result.returncode != 0:
        msg = f'Failed to generate improved description: {result.stderr}'
        raise RuntimeError(msg)

    new_desc = result.stdout.strip().strip('"\'')

    # Auto-shorten if too long
    if len(new_desc) > MAX_DESCRIPTION_LENGTH:
        new_desc = _shorten_description(new_desc, model)

    return new_desc


def _shorten_description(description: str, model: str) -> str:
    prompt = f"""This description is {len(description)} characters but must be under {MAX_DESCRIPTION_LENGTH}.
Shorten it while preserving the key trigger phrases and intent.

Current: {description}

Return ONLY the shortened description. No explanation.
"""
    result = subprocess.run(
        ['claude', '-p', prompt, '--model', model, '--output-format', 'text'],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )

    if result.returncode == 0:
        shortened = result.stdout.strip().strip('"\'')
        if len(shortened) <= MAX_DESCRIPTION_LENGTH:
            return shortened

    # Fallback: truncate at last sentence boundary
    truncated = description[:MAX_DESCRIPTION_LENGTH]
    last_period = truncated.rfind('.')
    if last_period > MAX_DESCRIPTION_LENGTH * TRAIN_RATIO:
        truncated = truncated[: last_period + 1]
    return truncated
