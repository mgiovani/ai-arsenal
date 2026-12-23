import json
from pathlib import Path

EXPECTED_TWO = 2
OPUS_HIGH_2280 = ('claude-opus-5-6', 'high', '2.1.280')

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2] / 'skills' / 'optimize-ai-setup' / 'scripts'
)


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(r) for r in records) + '\n', encoding='utf-8')


def _usage_line(
    *,
    request_id: str,
    meta: tuple[str, str, str],  # (model, effort, version)
    ts: str,
    usage: dict,  # input_tok, read_tok, write_1h=0, write_5m=0
) -> dict:
    model, effort, version = meta
    return {
        'type': 'assistant',
        'isSidechain': False,
        'requestId': request_id,
        'effort': effort,
        'version': version,
        'timestamp': ts,
        'message': {
            'model': model,
            'content': [],
            'usage': {
                'input_tokens': usage['input_tok'],
                'cache_read_input_tokens': usage['read_tok'],
                'cache_creation': {
                    'ephemeral_1h_input_tokens': usage.get('write_1h', 0),
                    'ephemeral_5m_input_tokens': usage.get('write_5m', 0),
                },
            },
        },
    }
