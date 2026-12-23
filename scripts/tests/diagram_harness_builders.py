BUILDER_CASES_JS = r"""{
  // TC-1/TC-2: call every public Render.diagram.<type> builder directly (not
  // just the internal Render.diagram._ helpers), one refusal case per
  // honesty/budget rule in references/diagrams.md's "Budgets and honesty"
  // table plus one valid input per type. A refusal is an `.empty`/"Not
  // drawn" block; a case that throws instead (e.g. a rule not landed yet)
  // is recorded as a 'threw:<message>' string so it fails its own
  // assertion cleanly instead of crashing every other case in this fixture.
  const diag = sandbox.window.Render.diagram;
  const DIAGRAM_CASES = [
    ['dependency-over-budget', () => diag.dependency({
      anchor: 'diagram-dep-bad', title: 'Too many nodes',
      nodes: Array.from({ length: 10 }, (_, i) => ({ id: `n${i}`, label: `N${i}` })),
      edges: [],
    })],
    ['dependency-ok', () => diag.dependency({
      anchor: 'diagram-dep-ok', title: 'Small graph',
      nodes: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
      edges: [{ from: 'a', to: 'b' }],
    })],
    ['sequence-unknown-participant', () => diag.sequence({
      anchor: 'diagram-seq-bad', title: 'Bad message',
      participants: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
      messages: [{ from: 'a', to: 'z', label: 'hi' }],
    })],
    ['sequence-ok', () => diag.sequence({
      anchor: 'diagram-seq-ok', title: 'Ok exchange',
      participants: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
      messages: [{ from: 'a', to: 'b', label: 'hi' }],
    })],
    ['state-multiple-initial', () => diag.state({
      anchor: 'diagram-state-bad', title: 'Two starts',
      states: [
        { id: 'a', label: 'A', initial: true }, { id: 'b', label: 'B', initial: true },
      ],
      transitions: [{ from: 'a', to: 'b', label: 'go' }],
    })],
    ['state-ok', () => diag.state({
      anchor: 'diagram-state-ok', title: 'One start',
      states: [{ id: 'a', label: 'A', initial: true }, { id: 'b', label: 'B' }],
      transitions: [{ from: 'a', to: 'b', label: 'go' }],
    })],
    ['flowchart-decision-single-branch', () => diag.flowchart({
      anchor: 'diagram-flow-bad', title: 'One branch',
      nodes: [{ id: 'a', label: 'A', kind: 'decision' }, { id: 'b', label: 'B' }],
      edges: [{ from: 'a', to: 'b', label: 'yes' }],
    })],
    ['flowchart-ok', () => diag.flowchart({
      anchor: 'diagram-flow-ok', title: 'Two branches',
      nodes: [
        { id: 'a', label: 'A', kind: 'decision' },
        { id: 'b', label: 'B' }, { id: 'c', label: 'C' },
      ],
      edges: [{ from: 'a', to: 'b', label: 'yes' }, { from: 'a', to: 'c', label: 'no' }],
    })],
    ['swimlane-unknown-lane', () => diag.swimlane({
      anchor: 'diagram-lane-bad', title: 'Bad lane',
      lanes: [{ id: 'l1', label: 'L1' }],
      steps: [{ id: 's1', label: 'S1', lane: 'zzz' }],
      edges: [],
    })],
    ['swimlane-ok', () => diag.swimlane({
      anchor: 'diagram-lane-ok', title: 'One lane',
      lanes: [{ id: 'l1', label: 'L1' }],
      steps: [{ id: 's1', label: 'S1', lane: 'l1' }],
      edges: [],
    })],
    ['cycle-too-few-stages', () => diag.cycle({
      anchor: 'diagram-cycle-bad', title: 'Two stages',
      stages: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }],
    })],
    ['cycle-ok', () => diag.cycle({
      anchor: 'diagram-cycle-ok', title: 'Three stages',
      stages: [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }, { id: 'c', label: 'C' }],
    })],
    ['architecture-no-zones', () => diag.architecture({
      anchor: 'diagram-arch-bad', title: 'No zones',
      zones: [], components: [], edges: [],
    })],
    ['architecture-ok', () => diag.architecture({
      anchor: 'diagram-arch-ok', title: 'One zone',
      zones: [{ id: 'z1', label: 'Z1' }],
      components: [{ id: 'c1', label: 'C1', zone: 'z1' }],
      edges: [],
    })],
    ['er-unknown-field', () => diag.er({
      anchor: 'diagram-er-bad', title: 'Bad relation',
      entities: [{ id: 'e1', label: 'E1', fields: [{ name: 'id' }] }],
      relations: [{ from: 'e1.id', to: 'e1.zzz', card: '1:n' }],
    })],
    ['er-ok', () => diag.er({
      anchor: 'diagram-er-ok', title: 'One relation',
      entities: [
        { id: 'e1', label: 'E1', fields: [{ name: 'id' }] },
        { id: 'e2', label: 'E2', fields: [{ name: 'id' }, { name: 'e1_id' }] },
      ],
      relations: [{ from: 'e1.id', to: 'e2.e1_id', card: '1:n' }],
    })],
    ['containment-too-deep', () => diag.containment({
      anchor: 'diagram-cont-bad', title: 'Too deep',
      boxes: [{
        label: 'A',
        children: [{
          label: 'B',
          children: [{ label: 'C', children: [{ label: 'D' }] }],
        }],
      }],
    })],
    ['containment-ok', () => diag.containment({
      anchor: 'diagram-cont-ok', title: 'Shallow',
      boxes: [{ label: 'A', children: [{ label: 'B' }] }],
    })],
    ['gantt-bad-date', () => diag.gantt({
      anchor: 'diagram-gantt-bad', title: 'Bad window',
      start: '2024-1-1', end: '2024-01-10',
      tasks: [{ id: 't1', label: 'T1', start: '2024-01-02', end: '2024-01-05' }],
    })],
    ['gantt-ok', () => diag.gantt({
      anchor: 'diagram-gantt-ok', title: 'One task',
      start: '2024-01-01', end: '2024-01-10',
      tasks: [{ id: 't1', label: 'T1', start: '2024-01-02', end: '2024-01-05' }],
    })],
    ['kanban-bad-limit', () => diag.kanban({
      anchor: 'diagram-kanban-bad', title: 'Bad limit',
      columns: [{ id: 'c1', label: 'C1', limit: 0, cards: [] }],
    })],
    ['kanban-ok', () => diag.kanban({
      anchor: 'diagram-kanban-ok', title: 'One column',
      columns: [{ id: 'c1', label: 'C1', limit: 3, cards: [{ label: 'Card 1' }] }],
    })],
    ['storymap-unknown-release', () => diag.storymap({
      anchor: 'diagram-story-bad', title: 'Bad release',
      activities: [{ id: 'a1', label: 'A1', stories: [{ label: 'S1', release: 'zzz' }] }],
      releases: [{ id: 'r1', label: 'R1' }],
    })],
    ['storymap-ok', () => diag.storymap({
      anchor: 'diagram-story-ok', title: 'One story',
      activities: [{ id: 'a1', label: 'A1', stories: [{ label: 'S1', release: 'r1' }] }],
      releases: [{ id: 'r1', label: 'R1' }],
    })],
    ['quadrant-coordinate-out-of-range', () => diag.quadrant({
      anchor: 'diagram-quad-bad', title: 'Bad coordinate',
      x: { label: 'X', low: 'Lo', high: 'Hi' }, y: { label: 'Y', low: 'Lo', high: 'Hi' },
      items: [{ label: 'Item', x: 1.5, y: 0.5 }],
    })],
    // Missing x/y axes: the engine's own refusal for this lands separately
    // (see the calling task); this case pins the contract down regardless
    // of which side lands first.
    ['quadrant-missing-axes', () => diag.quadrant({
      anchor: 'diagram-quad-noaxes', title: 'No axes',
      items: [{ label: 'Item', x: 0.5, y: 0.5 }],
    })],
    ['quadrant-ok', () => diag.quadrant({
      anchor: 'diagram-quad-ok', title: 'One item',
      x: { label: 'X', low: 'Lo', high: 'Hi' }, y: { label: 'Y', low: 'Lo', high: 'Hi' },
      items: [{ label: 'Item', x: 0.5, y: 0.5 }],
    })],
    ['fishbone-too-few-categories', () => diag.fishbone({
      anchor: 'diagram-fish-bad', title: 'One category',
      effect: 'Effect', causes: [{ label: 'C1', items: ['x'] }],
    })],
    ['fishbone-ok', () => diag.fishbone({
      anchor: 'diagram-fish-ok', title: 'Two categories',
      effect: 'Effect',
      causes: [{ label: 'C1', items: ['x'] }, { label: 'C2', items: ['y'] }],
    })],
    ['waterfall-total-mismatch', () => diag.waterfall({
      anchor: 'diagram-wf-bad', title: 'Bad total',
      start: { label: 'Start', value: 100 },
      steps: [{ label: 'S1', delta: 10 }],
      end: { label: 'End', value: 200 },
    })],
    ['waterfall-ok', () => diag.waterfall({
      anchor: 'diagram-wf-ok', title: 'Good total',
      start: { label: 'Start', value: 100 },
      steps: [{ label: 'S1', delta: 10 }],
      end: { label: 'End', value: 110 },
    })],
    ['treemap-sum-mismatch', () => diag.treemap({
      anchor: 'diagram-tm-bad-sum', title: 'Bad sum',
      items: [{ label: 'A', value: 10 }, { label: 'B', value: 10 }], total: 100,
    })],
    ['treemap-cell-too-small', () => diag.treemap({
      anchor: 'diagram-tm-bad-cell', title: 'Tiny cell',
      items: [{ label: 'A', value: 99 }, { label: 'B', value: 1 }],
    })],
    ['treemap-ok', () => diag.treemap({
      anchor: 'diagram-tm-ok', title: 'Two cells',
      items: [{ label: 'A', value: 60 }, { label: 'B', value: 40 }],
    })],
    ['funnel-stage-grows', () => diag.funnel({
      anchor: 'diagram-fn-bad', title: 'Grows',
      stages: [{ label: 'S1', value: 50 }, { label: 'S2', value: 100 }],
    })],
    ['funnel-ok', () => diag.funnel({
      anchor: 'diagram-fn-ok', title: 'Shrinks',
      stages: [{ label: 'S1', value: 100 }, { label: 'S2', value: 50 }],
    })],
    ['line-length-mismatch', () => diag.line({
      anchor: 'diagram-ln-bad', title: 'Bad length',
      x: { ticks: [1, 2, 3], label: 'X' }, y: {},
      series: [{ label: 'S1', values: [1, 2] }],
    })],
    ['line-ok', () => diag.line({
      anchor: 'diagram-ln-ok', title: 'Good length',
      x: { ticks: [1, 2, 3], label: 'X' }, y: {},
      series: [{ label: 'S1', values: [1, 2, 3] }],
    })],
"""
