import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import CodeStepEditor from '../components/editor/CodeStepEditor';
import { generateCodeStep, testCodeStep } from '../api/codeSteps';
import type { TransformerConfig } from '../types/node';

vi.mock('../api/codeSteps');

const CODE = "def run(input):\n    return input['amount'] * 1.24\n";
const WORKED = { ok: true, output: 124, stdout: '', error: '', code_hash: 'h1' };

/** The editor as the settings panel holds it: the config lives above it. */
function Holder({ start, seen }: { start: TransformerConfig; seen: (c: TransformerConfig) => void }) {
  const [config, setConfig] = useState(start);
  return <CodeStepEditor config={config} onChange={(u) => { const next = { ...config, ...u }; seen(next); setConfig(next); }} />;
}

function show(start: TransformerConfig = {}) {
  const seen = vi.fn();
  render(<Holder start={{ transform_type: 'code', ...start }} seen={seen} />);
  return { seen, last: () => seen.mock.calls.at(-1)?.[0] as TransformerConfig };
}

describe('CodeStepEditor', () => {
  beforeEach(() => vi.clearAllMocks());

  it('generates the step from the description, shows the result, and approves with the hash of that try', async () => {
    vi.mocked(generateCodeStep).mockResolvedValue({ code: CODE, sample_input: '{"amount": 100}', result: WORKED });
    const user = userEvent.setup();
    const { last } = show();

    await user.type(screen.getByLabelText(/what should this step do/i), 'Add VAT');
    await user.click(screen.getByRole('button', { name: /generate step/i }));

    expect(generateCodeStep).toHaveBeenCalledWith('Add VAT', '');
    expect(await screen.findByText('124')).toBeInTheDocument();
    expect(screen.getByText(/needs approval: the workflow does not start until.*approved and saved/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /approve/i }));

    expect(last()).toMatchObject({ code: CODE, sample_input: '{"amount": 100}', approved_code_hash: 'h1' });
    expect(screen.getByText(/approved: this code runs.*once the step is saved/i)).toBeInTheDocument();
  });

  it('cannot approve a step that failed on the sample', async () => {
    vi.mocked(testCodeStep).mockResolvedValue({ ok: false, output: null, stdout: '', error: "KeyError: 'amount'", code_hash: null });
    const user = userEvent.setup();
    show({ code: CODE, sample_input: '{}' });

    await user.click(screen.getByRole('button', { name: /test on sample/i }));

    expect(await screen.findByText("KeyError: 'amount'")).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /approve/i })).toBeDisabled();
  });

  it('editing approved code takes the approval away', async () => {
    const user = userEvent.setup();
    const { last } = show({ code: CODE, approved_code_hash: 'h1' });
    expect(screen.getByText(/approved: this code runs/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: /view code/i }));
    await user.type(screen.getByLabelText('Step code'), '#');

    expect(last().approved_code_hash).toBeNull();
    expect(screen.getByText(/needs approval/i)).toBeInTheDocument();
  });

  it('takes code that was written elsewhere, also into an empty step', async () => {
    const user = userEvent.setup();
    const { last } = show();
    await user.click(screen.getByRole('button', { name: 'Write or paste code' }));
    await user.click(screen.getByLabelText('Step code'));
    await user.paste(CODE);
    expect(last()).toMatchObject({ code: CODE, approved_code_hash: null });
    await user.clear(screen.getByLabelText('Step code'));
    expect(screen.getByLabelText('Step code')).toBeInTheDocument();
  });

  it('has its code open when somebody comes for it', () => {
    render(<CodeStepEditor config={{ transform_type: 'code' }} onChange={vi.fn()} isCodeOpen />);
    expect(screen.getByLabelText('Step code')).toBeInTheDocument();
  });

  it('tells why the step could not be generated', async () => {
    vi.mocked(generateCodeStep).mockRejectedValue(new Error('The code must define a function run(input).'));
    const user = userEvent.setup();
    show({ description_of_step: 'Say hello' });

    await user.click(screen.getByRole('button', { name: /generate step/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('run(input)');
  });
});
