import type { ChangeItem, Changes } from '../types/workflowPlanner';

const item = (action: ChangeItem['action'], step: string, more: Partial<ChangeItem>): ChangeItem => ({
  action, node_id: null, step, node_type: null, kind: null, tab: null, key: null, field: null, before: null, after: null, why: '',
  details: null, ...more,
});
const agent = { node_type: 'agent', kind: 'agent' } as const;
const check = { node_id: 'n-check', node_type: 'human', kind: 'approval' } as const;

/** Changes of a saved workflow as guidance.py of the backend makes them. */
export const CHANGES: Changes = {
  workflow_id: 'wf',
  base: 'as-read',
  items: [
    item('change_workflow', 'Posts', { key: 'name', field: 'Name', before: 'Posts', after: 'House posts', why: 'It fits better.' }),
    item('add_step', 'Draw', {
      ...agent, why: 'You want a picture.',
      details: [
        { tab: 'general', key: 'name', field: 'Name', value: 'Draw' },
        { tab: 'prompt', key: 'role', field: 'Role', value: 'You draw <b>houses</b>.' },
        { tab: 'prompt', key: 'constraints', field: 'Constraints', value: null },
        { tab: 'llm', key: 'makes', field: 'LLM Configuration', value: 'openai/dall-e-3' },
      ],
    }),
    item('remove_arrow', 'Check', {
      ...check, before: 'Check → Publish (approved)', why: 'The picture comes first.',
      details: { from: 'Check', to: 'Publish', condition: 'approved' },
    }),
    item('add_arrow', 'Check', {
      ...check, after: 'Check → Draw (approved)', why: 'The picture comes first.',
      details: { from: 'Check', to: 'Draw', condition: 'approved' },
    }),
    item('add_arrow', 'Draw', { ...agent, after: 'Draw → Publish', details: { from: 'Draw', to: 'Publish', condition: null } }),
    item('change', 'Draft Post', {
      ...agent, node_id: 'n-draft', tab: 'prompt', key: 'constraints', field: 'Constraints',
      before: 'Be kind. Write at most 200 words.', after: 'Be kind. Write at most 100 words.', why: 'You asked for a shorter text.',
    }),
    item('change', 'Draft Post', {
      ...agent, node_id: 'n-draft', tab: 'prompt', key: 'structure', field: 'Output Structure', before: 'A title and a text.', why: 'Not needed.',
    }),
    item('change', 'Check', {
      ...check, tab: 'config', key: 'expires_after_minutes', field: 'Expires after', after: '60 minutes', why: 'It must not wait for ever.',
    }),
    item('remove_step', 'Old Step', { ...agent, node_id: 'n-old', why: 'Nothing leads to it.' }),
  ],
  notes: ["Each run of 'Draw' is paid."],
  claims: [{ step: 'Draw', tools: [], text: "'Draw' makes an image, which is paid, without an approval before it." }],
  models: [{ step: 'Draw', kind: 'image', model: 'dall-e-3', options: { quality: 'hd' }, price: 'About $0.04 per image' }],
};
