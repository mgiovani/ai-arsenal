#!/usr/bin/env python3

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def generate_html_report(skill_path: Path, results: list[dict], metrics: dict) -> Path:
    html_path = skill_path / 'evals' / 'report.html'

    rows = []
    for result in sorted(results, key=lambda r: r.get('eval_id', '')):
        eval_id = result.get('eval_id', '')
        score = result.get('score', 0)
        comparison = result.get('comparison', '')
        verdict_map = {
            'output_a_better': 'With-Skill Better',
            'output_b_better': 'Baseline Better',
            'equivalent': 'Equivalent',
        }
        expectations = result.get('expectations', [])
        passed = sum(1 for e in expectations if e.get('output_a_pass'))
        total = len(expectations)

        rows.append(
            f'<tr><td>{eval_id}</td><td>{score}/5</td>'
            f'<td>{verdict_map.get(comparison, comparison)}</td>'
            f'<td>{passed}/{total}</td>'
            f'<td>{result.get("eval_feedback", "")}</td></tr>'
        )

    html = f"""<!DOCTYPE html>
<html><head><title>Eval Report: {skill_path.name}</title>
<style>body{{font-family:sans-serif;max-width:1000px;margin:2em auto;}}
table{{border-collapse:collapse;width:100%;}}
th,td{{border:1px solid #ccc;padding:8px;text-align:left;}}
th{{background:#f5f5f5;}}</style></head>
<body>
<h1>Eval Report: {skill_path.name}</h1>
<h2>Metrics</h2>
<p>Total Evals: {metrics.get('total_evals', 0)} | Mean Score: {metrics.get('mean_score', 0)}/5 | With-Skill Wins: {metrics.get('with_skill_wins', 0)}</p>
<h2>Results</h2>
<table>
<tr><th>ID</th><th>Score</th><th>Verdict</th><th>Assertions</th><th>Feedback</th></tr>
{''.join(rows)}
</table>
</body></html>"""

    html_path.write_text(html, encoding='utf-8')
    return html_path
