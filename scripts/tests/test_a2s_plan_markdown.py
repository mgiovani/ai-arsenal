import re

from anything_to_skill.core import tokens
from anything_to_skill.plan.markdown import split_text
from anything_to_skill.plan.pack import HARD_MAX

from scripts.tests.a2s_plan_support import TWO, fenced_doc, prose

FENCE_LINE = re.compile(r'^ {0,3}(`{3,}|~{3,})')


def balanced(piece: str) -> bool:
    return sum(bool(FENCE_LINE.match(line)) for line in piece.splitlines()) % TWO == 0


def test_split_is_lossless_and_never_cuts_a_fence() -> None:
    text = fenced_doc(40)
    pieces = split_text(text)
    assert len(pieces) > 1
    assert ''.join(pieces) == text
    assert all(balanced(p) for p in pieces)
    assert all(tokens.count(p) <= HARD_MAX for p in pieces)


def test_split_paragraph_level_keeps_fence_with_blank_lines_whole() -> None:
    fence = '```sql\n' + 'select 1;\n\n' * 30 + '```\n'
    text = '\n\n'.join([prose(3000, 'a'), fence, prose(3000, 'b')])
    pieces = split_text(text)
    assert ''.join(pieces) == text
    assert all(balanced(p) for p in pieces)


def test_oversized_single_fence_is_kept_whole() -> None:
    fence = '```\n' + 'x = 1\n' * 3000 + '```\n'
    pieces = split_text('intro\n\n' + fence)
    assert any(fence in p for p in pieces)


def test_tilde_fence_and_longer_fence_containing_backticks() -> None:
    text = '~~~\n## nope\n~~~\n\n````md\n```\n## inner\n```\n````\n\n' + prose(9000)
    pieces = split_text(text, limit=500)
    assert ''.join(pieces) == text
    assert all(balanced(p) for p in pieces)
