import { useState } from 'react';
import { CheckCircle2, AlertTriangle, Sparkles, Play, Code2 } from 'lucide-react';
import Button from '../shared/Button';
import TextArea from '../shared/TextArea';
import { generateCodeStep, testCodeStep, type CodeStepResult } from '../../api/codeSteps';
import type { TransformerConfig } from '../../types/node';

interface CodeStepEditorProps {
  config: TransformerConfig;
  onChange: (updates: Partial<TransformerConfig>) => void;
  /** Somebody comes to paste or to read the code. */
  isCodeOpen?: boolean;
}

function shown(value: unknown): string {
  return typeof value === 'string' ? value : JSON.stringify(value, null, 2);
}

/** Describe a step, let the AI write it, try it on a sample, and approve it. Only approved code runs. */
export default function CodeStepEditor({ config, onChange, isCodeOpen = false }: CodeStepEditorProps) {
  const [busy, setBusy] = useState<'generate' | 'test' | null>(null);
  const [result, setResult] = useState<CodeStepResult | null>(null);
  const [failure, setFailure] = useState('');
  const [showCode, setShowCode] = useState(isCodeOpen);

  const code = config.code || '';
  const sample = config.sample_input || '';
  const description = config.description_of_step || '';
  const approved = Boolean(config.approved_code_hash) && Boolean(code);
  const canApprove = !approved && Boolean(result?.ok && result.code_hash);

  const run = async (kind: 'generate' | 'test') => {
    setBusy(kind);
    setFailure('');
    try {
      if (kind === 'generate') {
        const step = await generateCodeStep(description, sample);
        onChange({ code: step.code, sample_input: step.sample_input, approved_code_hash: null });
        setResult(step.result);
      } else {
        setResult(await testCodeStep(code, sample));
      }
    } catch (e) {
      setFailure(e instanceof Error ? e.message : 'The step could not be tried.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs">
        {approved ? (
          <span className="inline-flex items-center gap-1 text-success"><CheckCircle2 size={14} /> Approved: this code runs in the workflow once the step is saved</span>
        ) : (
          <span className="inline-flex items-center gap-1 text-warning"><AlertTriangle size={14} /> Needs approval: the workflow does not start until this step's code is approved and saved</span>
        )}
      </div>

      <TextArea
        label="What should this step do?"
        placeholder="e.g. Add 24% VAT to every line, then return the lines and the grand total, rounded to cents."
        value={description}
        onChange={(e) => onChange({ description_of_step: e.target.value })}
        rows={3}
      />
      <TextArea
        label="Sample input (what the step before produces)"
        placeholder='Paste an example, e.g. {"lines": [{"item": "Desk", "amount": 120}]}. Leave empty and the AI proposes one.'
        value={sample}
        onChange={(e) => { onChange({ sample_input: e.target.value }); setResult(null); }}
        rows={4}
        className="font-mono text-xs"
      />

      <div className="flex flex-wrap gap-2">
        <Button size="sm" onClick={() => run('generate')} disabled={!description.trim() || busy !== null}>
          <Sparkles size={14} /> {busy === 'generate' ? 'Generating…' : code ? 'Generate again' : 'Generate step'}
        </Button>
        <Button size="sm" variant="secondary" onClick={() => run('test')} disabled={!code || busy !== null}>
          <Play size={14} /> {busy === 'test' ? 'Testing…' : 'Test on sample'}
        </Button>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => onChange({ approved_code_hash: result?.code_hash ?? null })}
          disabled={!canApprove || busy !== null}
        >
          <CheckCircle2 size={14} /> Approve
        </Button>
      </div>

      {failure && <p role="alert" className="text-xs text-danger">{failure}</p>}
      {result && (
        <div className={`rounded-md border p-2 text-xs ${result.ok ? 'border-success/40' : 'border-danger/40'}`}>
          <p className="mb-1 text-ink-muted">{result.ok ? 'Result on the sample:' : 'The step failed on the sample:'}</p>
          <pre className="whitespace-pre-wrap font-mono text-ink-subtle">{result.ok ? shown(result.output) : result.error}</pre>
          {result.stdout && <pre className="mt-2 whitespace-pre-wrap font-mono text-line-strong">{result.stdout}</pre>}
        </div>
      )}

      <div>
        <button type="button" aria-expanded={showCode} className="inline-flex items-center gap-1 text-xs text-ink-muted hover:text-ink" onClick={() => setShowCode(!showCode)}>
          <Code2 size={14} /> {showCode ? 'Hide code' : code ? 'View code' : 'Write or paste code'}
        </button>
        {showCode && (
          <TextArea
            aria-label="Step code"
            value={code}
            onChange={(e) => { onChange({ code: e.target.value, approved_code_hash: null }); setResult(null); }}
            rows={10}
            className="mt-2 font-mono text-xs"
            spellCheck={false}
          />
        )}
      </div>
    </div>
  );
}
