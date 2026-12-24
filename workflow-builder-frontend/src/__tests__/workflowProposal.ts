import type { Proposal } from '../types/workflowPlanner';

const node = (id: string, node_type: string, name: string, config: object, description = '', why = '') =>
  ({ id, node_type, name, description, config, why });

/** A proposal as builder.py of the backend makes it. */
export function proposalOf(name: string, claims: Proposal['claims'] = []): Proposal {
  const nodes = [
    node('trigger', 'trigger', 'Chat Trigger', { trigger_service: 'chat' }),
    node('start', 'start', 'Start', {}),
    node('step-1', 'agent', 'Look up order', {
      skills: [{ tool: { name: 'Shop', source_tool: null } }, { tool: { name: 'My Word', source_tool: 'word_toolkit' } }],
      skill_approval_configs: { Shop: { enabled: true }, word_toolkit: { enabled: false } },
      output_format: 'json', capability: 'read_only', execution_mode: 'solo',
      prompt: {
        role: 'A careful clerk', task: 'Find the order <b>by its number</b>.', constraints: 'Change nothing.',
        structure: 'total: a number', examples: '',
      },
    }, 'Looks the order up', 'Everything else needs the order.'),
    node('step-2', 'transformer', 'Add up', {
      transform_type: 'code', description_of_step: 'Adds the lines', code: 'def run(input):\n    return {"total": 1}',
      sample_input: '{"lines": [7]}', approved_code_hash: null,
    }, 'Adds the lines', 'A sum must be exact.'),
    node('step-3', 'router', 'Large amount?', {
      router_type: 'rule',
      conditions: [
        { field: 'total', operator: 'greater_than', value: '1000', target: 'step-4' },
        { field: 'customer.kind', operator: 'contains', value: 'new since the last quarter', target: 'step-4' },
      ],
      otherwise_route: 'end',
    }, 'Looks at the total', 'Small amounts need nobody.'),
    node('step-4', 'human', 'Manager approves', {
      approval_mode: 'input', notification_channel: 'approvals_page', expires_after_minutes: 2880,
    }, 'May this be paid?', 'Large amounts need a person.'),
    node('step-5', 'router', 'Look again?', {
      router_type: 'decision', decision_instructions: 'Does the comment say what to change?', low_confidence_route: 'end',
    }, 'Reads the comment', 'Only a clear comment is worth a second try.'),
    node('end', 'end', 'End', {}),
  ];
  const ways: [string, string, string | null][] = [
    ['trigger', 'start', null], ['start', 'step-1', null], ['step-1', 'step-2', null], ['step-2', 'step-3', null],
    ['step-3', 'step-4', null], ['step-3', 'end', null], ['step-4', 'end', 'approved'], ['step-4', 'step-5', 'rejected'],
    ['step-5', 'step-1', null], ['step-5', 'end', null],
  ];
  const edges = ways.map(([source_id, target_id, condition], index) => (
    { id: `arrow-${index + 1}`, source_id, target_id, condition, source_handle: null, target_handle: null }));
  return {
    plan: {
      name,
      description: 'Checks what is to be paid.',
      steps: nodes.filter(({ id }) => id.startsWith('step')).map(({ name: step, why }) => (
        { name: step, why, needs_knowledge: step === 'Look up order', templates: step === 'Look up order' ? ['Price list', 'Brand'] : [] })),
    },
    bundle: {
      schema_version: '1.0', exported_at: '2026-12-23T10:00:00Z', source_instance: 'Workflow Planner', agents: [],
      workflows: [{
        id: 'workflow', name, description: '', nodes: nodes.map(({ why: _why, ...rest }) => rest), edges,
        state_config: {}, memory_config: {}, pii_guard_config: null,
      }],
    },
    notes: ["Choose a role in 'Manager approves'. Without one, any Builder may answer."],
    claims,
    models: [{ step: 'Look up order', kind: 'image', model: 'dall-e-3', options: { quality: 'hd', generate_audio: false }, price: null }],
  };
}
