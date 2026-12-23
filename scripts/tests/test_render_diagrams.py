# Stubbed globals let node load diagrams.js.

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts.tests.diagram_harness_builders import BUILDER_CASES_JS
from scripts.tests.diagram_harness_charts import CHART_CASES_JS
from scripts.tests.diagram_harness_layout import LAYOUT_PROBES_JS

ROOT = Path(__file__).resolve().parents[2]
DIAGRAMS_JS = ROOT / 'skills' / 'render' / 'assets' / 'diagrams.js'

HARNESS = LAYOUT_PROBES_JS + BUILDER_CASES_JS + CHART_CASES_JS


@pytest.fixture(scope='module')
def results() -> dict[str, Any]:
    node = shutil.which('node')
    if not node:
        pytest.skip('node not on PATH')
    harness = Path(__file__).with_name('_dg_harness.js')
    harness.write_text(HARNESS, encoding='utf-8')
    try:
        out = subprocess.run(
            [node, str(harness), str(DIAGRAMS_JS)],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
    finally:
        harness.unlink(missing_ok=True)
    return json.loads(out.stdout)


def test_longest_path_ranks(results: dict[str, Any]) -> None:
    assert results['ranks'] == {'a': 0, 'b': 1, 'c': 1, 'd': 2}


def test_cycle_yields_one_back_edge(results: dict[str, Any]) -> None:
    assert results['backCount'] == 1


SINGLE_CHAIN_COLS2 = 2  # one whole node-width in half-columns


def test_chain_stays_in_one_column(results: dict[str, Any]) -> None:
    assert results['cols2'] == SINGLE_CHAIN_COLS2


def test_squarify_areas_sum_to_rect(results: dict[str, Any]) -> None:
    assert results['squarifyTotal'] == pytest.approx(results['squarifyArea'], abs=1e-6)


def test_squarify_areas_proportional_to_value(results: dict[str, Any]) -> None:
    tolerance = 1e-6
    ratios = results['squarifyRatios']
    assert max(ratios) - min(ratios) < tolerance


def test_ticks_include_zero(results: dict[str, Any]) -> None:
    assert 0 in results['ticks']


def test_ticks_are_nice_numbers(results: dict[str, Any]) -> None:
    values = results['ticks']
    domain_min, domain_max = -3, 47
    step = values[1] - values[0]
    assert step > 0
    for a, b in itertools.pairwise(values):
        assert pytest.approx(b - a, abs=1e-9) == step
    assert values[0] <= domain_min
    assert values[-1] >= domain_max


def test_check_refuses_over_budget_dependency(results: dict[str, Any]) -> None:
    assert results['overBudget'] is not None


def test_check_refuses_duplicate_ids(results: dict[str, Any]) -> None:
    assert results['duplicateIds'] is not None


def test_check_allows_within_budget(results: dict[str, Any]) -> None:
    assert results['withinBudget'] is None


def test_layered_never_has_lane_edges_of_its_own(results: dict[str, Any]) -> None:
    # isLane is swimlane-only; rank skips use dummies.
    assert results['laneCount'] == 0


RANK_SKIP_SPAN = 3
RANK_SKIP_CHAIN_LENGTH = 4  # layFrom, 2 dummies, layTo


def test_rank_skipping_edge_gets_one_dummy_per_intermediate_rank(
    results: dict[str, Any],
) -> None:
    assert results['ptSpan'] == RANK_SKIP_SPAN
    assert results['ptChainLength'] == RANK_SKIP_CHAIN_LENGTH
    assert results['ptRev'] is False


def test_parent_with_two_children_is_centered(results: dict[str, Any]) -> None:
    assert results['parentCenter'] == pytest.approx(results['childMidpoint'])


def test_back_edge_is_reversed_for_layering_with_no_lane(results: dict[str, Any]) -> None:
    assert results['backRev'] is True
    assert results['backSpan'] == 1
    assert results['backChain'] == ['A', 'B']  # layFrom is e.to (A), not e.from
    assert results['backIsLane'] is False


TRANSPOSE_CROSSINGS_AFTER = 2


def test_transpose_lowers_crossings_on_a_crafted_case(results: dict[str, Any]) -> None:
    # Barycenter alone leaves 4 crossings; transpose: 2.
    assert results['transposeCrossings'] == TRANSPOSE_CROSSINGS_AFTER


def test_channel_track_counts_differ_busy_vs_quiet(results: dict[str, Any]) -> None:
    assert results['busyTracks'] > results['quietTracks']


FAN_MID_LO = 0.5
FAN_MID_HI = 0.75


def test_fan_frac_odd_middle_slot_is_off_centre(results: dict[str, Any]) -> None:
    # Regression: never exactly 0.5, within own slot.
    fan_frac_odd_middle = results['fanFracOddMiddle']
    assert fan_frac_odd_middle != pytest.approx(FAN_MID_LO)
    assert FAN_MID_LO < fan_frac_odd_middle < FAN_MID_HI


def test_fan_frac_even_sized_fan_is_untouched(results: dict[str, Any]) -> None:
    third = 1 / 3
    assert results['fanFracEven'] == [pytest.approx(third), pytest.approx(2 * third)]


def test_fan_frac_single_port_stays_centred(results: dict[str, Any]) -> None:
    assert results['fanFracSingle'] == pytest.approx(0.5)


STRAIGHT_SEGMENT_POINTS = 2


def test_port_between_overlapping_boxes_is_one_straight_segment(
    results: dict[str, Any],
) -> None:
    # Regression: overlapping boxes get one straight segment.
    assert results['portRuleLeftPoints'] == STRAIGHT_SEGMENT_POINTS
    assert results['portRuleRightPoints'] == STRAIGHT_SEGMENT_POINTS


# One refusal per documented rule, valid cases too.
DIAGRAM_CASE_EXPECTATIONS: dict[str, bool] = {
    'dependency-over-budget': True,
    'dependency-ok': False,
    'sequence-unknown-participant': True,
    'sequence-ok': False,
    'state-multiple-initial': True,
    'state-ok': False,
    'flowchart-decision-single-branch': True,
    'flowchart-ok': False,
    'swimlane-unknown-lane': True,
    'swimlane-ok': False,
    'cycle-too-few-stages': True,
    'cycle-ok': False,
    'architecture-no-zones': True,
    'architecture-ok': False,
    'er-unknown-field': True,
    'er-ok': False,
    'containment-too-deep': True,
    'containment-ok': False,
    'gantt-bad-date': True,
    'gantt-ok': False,
    'kanban-bad-limit': True,
    'kanban-ok': False,
    'storymap-unknown-release': True,
    'storymap-ok': False,
    'quadrant-coordinate-out-of-range': True,
    'quadrant-missing-axes': True,
    'quadrant-ok': False,
    'fishbone-too-few-categories': True,
    'fishbone-ok': False,
    'waterfall-total-mismatch': True,
    'waterfall-ok': False,
    'treemap-sum-mismatch': True,
    'treemap-cell-too-small': True,
    'treemap-ok': False,
    'funnel-stage-grows': True,
    'funnel-ok': False,
    'line-length-mismatch': True,
    'line-ok': False,
    'mindmap-one-branch': True,
    'mindmap-ok': False,
    'tree-two-roots': True,
    'tree-ok': False,
    'radar-value-out-of-range': True,
    'radar-ok': False,
    'slope-three-columns': True,
    'slope-ok': False,
    'scatter-point-outside-axis': True,
    'scatter-ok': False,
    'pyramid-narrows-in-middle': True,
    'pyramid-ok': False,
    'sankey-unbalanced-stage': True,
    'sankey-ok': False,
    'journey-score-out-of-range': True,
    'journey-ok': False,
    'venn-four-sets': True,
    'venn-ok': False,
    'wardley-components-collide': True,
    'wardley-ok': False,
    'blueprint-no-backstage': True,
    'blueprint-ok': False,
    'wardley-double-evolve': True,
    'blueprint-constructor-lane': True,
    'delta-identical': True,
    'delta-ok': False,
}


@pytest.mark.parametrize(
    ('case_name', 'expect_refused'), sorted(DIAGRAM_CASE_EXPECTATIONS.items())
)
def test_diagram_builder_refusal(
    results: dict[str, Any], case_name: str, expect_refused: bool
) -> None:
    case = results['diagramCases'][case_name]
    assert case['refused'] is expect_refused
    # containment's nested list is its own text alternative
    if not expect_refused and case_name != 'containment-ok':
        assert case['sr'], f'{case_name} has no text alternative'


DIAGRAM_REFUSAL_REASONS: dict[str, str] = {
    'mindmap-one-branch': 'branch',
    'tree-two-roots': 'root',
    'radar-value-out-of-range': 'outside 0..',
    'scatter-point-outside-axis': 'outside the axis',
    'pyramid-narrows-in-middle': 'not a pyramid',
    'sankey-unbalanced-stage': 'exactly what it takes',
    'journey-score-out-of-range': 'outside -2..2',
    'venn-four-sets': 'sets',
    'wardley-components-collide': 'on top of each other',
    'wardley-double-evolve': 'more than one evolve',
    'blueprint-no-backstage': 'backstage',
    'blueprint-constructor-lane': 'lane',
    'delta-identical': 'identical',
}


@pytest.mark.parametrize(
    ('case_name', 'fragment'), sorted(DIAGRAM_REFUSAL_REASONS.items())
)
def test_diagram_refusal_reason(
    results: dict[str, Any], case_name: str, fragment: str
) -> None:
    assert fragment.lower() in results['diagramCases'][case_name]['reason'].lower()


ROOT_LEFT_OVERLAP = (150, 250)
ROOT_RIGHT_OVERLAP = (350, 450)


def test_port_between_overlapping_boxes_lands_in_the_overlap(
    results: dict[str, Any],
) -> None:
    # Shared x lies in the overlap, not center.
    left_x = results['portRuleLeftX']
    right_x = results['portRuleRightX']
    assert left_x[0] == pytest.approx(left_x[1])
    assert ROOT_LEFT_OVERLAP[0] < left_x[0] < ROOT_LEFT_OVERLAP[1]
    assert right_x[0] == pytest.approx(right_x[1])
    assert ROOT_RIGHT_OVERLAP[0] < right_x[0] < ROOT_RIGHT_OVERLAP[1]
