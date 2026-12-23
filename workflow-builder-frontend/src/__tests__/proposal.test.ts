import { expect, it } from 'vitest';
import { drawProposal } from '../utils/proposal';
import { proposalOf } from './workflowProposal';

type Way = { points: { x: number; y: number }[]; label: { x: number; y: number } };

/** The fixture with both answers of the approval leading to End. */
function bothToEnd() {
  const proposal = proposalOf('Check');
  const { edges } = proposal.bundle.workflows[0];
  edges.find((edge) => edge.condition === 'rejected')!.target_id = 'end';
  return proposal;
}

it('gives two arrows between the same steps ways of their own, with labels that do not touch', () => {
  const { edges } = drawProposal(bothToEnd());
  const [approved, rejected] = ['Approved', 'Rejected'].map((label) => edges.find((edge) => edge.label === label)!.data as unknown as Way);
  // Each label is about 72 wide and 24 high. "Approved" leaves its step at the left.
  expect(rejected.label.x - approved.label.x).toBeGreaterThan(72);
});

it('puts no label on a step', () => {
  const { nodes, edges } = drawProposal(bothToEnd());
  for (const edge of edges.filter(({ type, label }) => type === 'routed' && label)) {
    const { x, y } = (edge.data as unknown as Way).label;
    for (const { position } of nodes) {
      expect(x > position.x && x < position.x + 220 && y > position.y && y < position.y + 130).toBe(false);
    }
  }
});

it('leads an arrow back round all steps', () => {
  const { nodes, edges } = drawProposal(proposalOf('Check'));
  const back = edges.filter(({ data }) => data?.back);
  expect(back.map(({ source, target }) => [source, target])).toEqual([['step-5', 'step-1']]);
  const right = Math.max(...nodes.map(({ position }) => position.x + 220));
  expect((back[0].data!.back as { lane: number }).lane).toBeGreaterThanOrEqual(right);
});

it('has what follows "Approved" at the left of what follows "Rejected", where the arrows begin', () => {
  const proposal = proposalOf('Check');
  const { nodes, edges } = proposal.bundle.workflows[0];
  nodes.push({ id: 'step-6', node_type: 'agent', name: 'Pay', description: '', config: {} });
  edges.find((edge) => edge.condition === 'approved')!.target_id = 'step-6';
  edges.push({ id: 'arrow-pay', source_id: 'step-6', target_id: 'end', condition: null });
  const xOf = (order: typeof edges) => {
    proposal.bundle.workflows[0].edges = order;
    const drawn = drawProposal(proposal).nodes;
    return ['step-6', 'step-5'].map((id) => drawn.find((node) => node.id === id)!.position.x);
  };
  for (const order of [edges, [...edges].reverse()]) {
    const [pay, again] = xOf(order);
    expect(pay).toBeLessThan(again);
  }
});

it('does not cross the two answers of an approval on their way to steps in the same row', () => {
  const proposal = proposalOf('Check');
  const { nodes, edges } = proposal.bundle.workflows[0];
  nodes.length = 0;
  edges.length = 0;
  const add = (id: string, node_type: string) => nodes.push({ id, node_type, name: id, description: '', config: {} });
  add('start', 'start');
  add('which', 'router');
  for (const id of ['finance', 'manager']) add(id, 'human');
  for (const id of ['again', 'book']) add(id, 'agent');
  add('end', 'end');
  const ways: [string, string, string | null][] = [
    ['start', 'which', null], ['which', 'finance', null], ['which', 'manager', null], ['which', 'book', null],
    ['finance', 'book', 'approved'], ['finance', 'again', 'rejected'],
    ['manager', 'book', 'approved'], ['manager', 'again', 'rejected'], ['again', 'end', null], ['book', 'end', null],
  ];
  ways.forEach(([source_id, target_id, condition], i) => edges.push({ id: `a${i}`, source_id, target_id, condition }));
  const drawn = drawProposal(proposal);
  const xOf = (id: string) => drawn.nodes.find((node) => node.id === id)!.position.x;
  const labelOf = (source: string, label: string) =>
    (drawn.edges.find((edge) => edge.source === source && edge.label === label)!.data as unknown as Way).label.x;
  expect(xOf('book')).toBeLessThan(xOf('again'));
  for (const id of ['finance', 'manager']) expect(labelOf(id, 'Approved')).toBeLessThan(labelOf(id, 'Rejected'));
});
