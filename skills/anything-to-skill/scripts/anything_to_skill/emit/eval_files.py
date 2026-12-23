import json
from typing import Any

from anything_to_skill.emit.templates import render

NEGATIVE_TRIGGERS = [
    'write a python script that renames files by date',
    'fix the layout bug in this css grid',
    'summarize the attached meeting transcript',
]


def _eval_files(name: str, topic: str, plan: dict[str, Any]) -> tuple[str, str]:
    top = sorted(
        plan.get('sections', []),
        key=lambda s: -sum(f.get('tokens', 0) for f in s.get('files', [])),
    )[:3]
    cases = [
        {
            'id': f'route-{s.get("slug", i)}',
            'prompt': f'Using the {name} skill, explain what the reference says about {s.get("title") or s.get("slug")}.',
            'assertions': [
                'Reads references/INDEX.md before opening any reference file',
                f'Opens a file under references/ that covers {s.get("title") or s.get("slug")}',
                'Names the reference file the answer came from',
            ],
        }
        for i, s in enumerate(top)
    ] or [
        {
            'id': 'basic-lookup',
            'prompt': f'Using the {name} skill, answer a question about {topic}.',
            'assertions': ['Reads references/INDEX.md before opening any reference file'],
        }
    ]
    queries = [{'query': f'help me with {topic}', 'should_trigger': True}]
    queries += [
        {
            'query': f'what does the documentation say about {s.get("title") or s.get("slug")}',
            'should_trigger': True,
        }
        for s in top
    ]
    queries += [{'query': q, 'should_trigger': False} for q in NEGATIVE_TRIGGERS]

    def dump(data: object) -> str:
        return json.dumps(data, indent=2, ensure_ascii=False)

    return (
        render('evals.json.tmpl', skill=json.dumps(name), evals=dump(cases)),
        render('trigger-eval.json.tmpl', queries=dump(queries)),
    )
