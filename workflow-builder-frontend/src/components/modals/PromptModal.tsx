import { useState, useEffect } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import TextArea from '../shared/TextArea';
import Button from '../shared/Button';
import { usePromptStore } from '../../stores/promptStore';
import { useUIStore } from '../../stores/uiStore';
import type { PromptConfig, NodeType } from '../../types/node';

interface FieldLabels {
  role: string;
  rolePlaceholder: string;
  task: string;
  taskPlaceholder: string;
  constraints: string;
  constraintsPlaceholder: string;
  structure: string;
  structurePlaceholder: string;
  examples: string;
  examplesPlaceholder: string;
}

const DEFAULT_LABELS: FieldLabels = {
  role: 'Role',
  rolePlaceholder: 'e.g., You are the Research Specialist.',
  task: 'Execution Protocol (SOP)',
  taskPlaceholder: 'Step-by-step execution instructions...',
  constraints: 'Constraints',
  constraintsPlaceholder: 'Anti-hallucination rules, reporting requirements...',
  structure: 'Output Structure',
  structurePlaceholder: 'How the agent should format its response...',
  examples: 'Examples',
  examplesPlaceholder: 'Few-shot examples to guide the agent (optional)',
};

const FIELD_LABELS_BY_TYPE: Partial<Record<NodeType, Partial<FieldLabels>>> = {
  supervisor: {
    task: 'Operating Principles',
    taskPlaceholder: 'Delegation, diagnostic review, and escalation rules...',
    constraintsPlaceholder: 'Parameter guessing restrictions, completion criteria...',
    structurePlaceholder: 'JSON output schema for routing decisions...',
  },
  human: {
    rolePlaceholder: 'e.g., You are the Clarification Liaison.',
    task: 'Operating Protocol',
    taskPlaceholder: 'Steps for analyzing gaps and generating questions...',
    constraintsPlaceholder: 'Action restrictions, focus rules...',
    structurePlaceholder: 'Format of the clarification message...',
  },
};

function getLabels(nodeType?: NodeType): FieldLabels {
  if (!nodeType) return DEFAULT_LABELS;
  const overrides = FIELD_LABELS_BY_TYPE[nodeType];
  if (!overrides) return DEFAULT_LABELS;
  return { ...DEFAULT_LABELS, ...overrides };
}

interface PromptModalProps {
  open: boolean;
  onClose: () => void;
  initial?: PromptConfig;
  promptId?: string;
  nodeType?: NodeType;
  onSave: (prompt: PromptConfig, savedId?: string) => void;
}

const EMPTY: PromptConfig = {
  role: '',
  task: '',
  constraints: '',
  structure: '',
  examples: '',
};

export default function PromptModal({ open, onClose, initial, promptId, nodeType, onSave }: PromptModalProps) {
  const createPrompt = usePromptStore((s) => s.createPrompt);
  const updatePromptInLibrary = usePromptStore((s) => s.updatePrompt);
  const addToast = useUIStore((s) => s.addToast);

  const [prompt, setPrompt] = useState<PromptConfig>(initial || EMPTY);
  const [promptName, setPromptName] = useState('');
  const [saveToLibrary, setSaveToLibrary] = useState(!promptId);
  const [saving, setSaving] = useState(false);

  const labels = getLabels(nodeType);

  useEffect(() => {
    if (open) {
      setPrompt(initial || EMPTY);
      setSaveToLibrary(!promptId);
      setPromptName('');
    }
  }, [open, initial, promptId]);

  const update = (field: keyof PromptConfig, value: string) => {
    setPrompt((p) => ({ ...p, [field]: value }));
  };

  const handleSave = async () => {
    setSaving(true);
    try {
      let savedId = promptId;

      if (saveToLibrary && !promptId) {
        if (!promptName.trim()) {
          addToast('Prompt name is required to save to library', 'error');
          setSaving(false);
          return;
        }
        const created = await createPrompt({
          name: promptName.trim(),
          role: prompt.role,
          task: prompt.task,
          constraints: prompt.constraints,
          structure: prompt.structure,
          examples: prompt.examples,
        });
        savedId = created.id;
        addToast('Prompt saved to library', 'success');
      } else if (promptId) {
        await updatePromptInLibrary(promptId, {
          role: prompt.role,
          task: prompt.task,
          constraints: prompt.constraints,
          structure: prompt.structure,
          examples: prompt.examples,
        });
      }

      onSave(prompt, savedId);
      onClose();
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Configure Prompt" size="large">
      <div className="flex flex-col flex-1 min-h-0 gap-4">
        {!promptId && (
          <div className="space-y-3 shrink-0">
            <label className="flex items-center gap-3 cursor-pointer">
              <input
                type="checkbox"
                checked={saveToLibrary}
                onChange={(e) => setSaveToLibrary(e.target.checked)}
                className="accent-spotify-green"
              />
              <span className="text-sm text-spotify-silver">Save to Prompt Library</span>
            </label>
            {saveToLibrary && (
              <Input
                label="Prompt Name"
                placeholder="e.g., Customer Support Agent"
                value={promptName}
                onChange={(e) => setPromptName(e.target.value)}
              />
            )}
          </div>
        )}

        {promptId && (
          <div className="flex items-center gap-2 p-2 rounded-lg bg-spotify-green/10 border border-spotify-green/20 shrink-0">
            <p className="text-xs text-spotify-green">
              Linked to library prompt. Changes will update the library entry.
            </p>
          </div>
        )}

        <div className="flex flex-col flex-1 min-h-0 gap-4">
          <TextArea
            label={labels.role}
            placeholder={labels.rolePlaceholder}
            value={prompt.role}
            onChange={(e) => update('role', e.target.value)}
            fill
          />
          <TextArea
            label={labels.task}
            placeholder={labels.taskPlaceholder}
            value={prompt.task}
            onChange={(e) => update('task', e.target.value)}
            fill
          />
          <TextArea
            label={labels.constraints}
            placeholder={labels.constraintsPlaceholder}
            value={prompt.constraints}
            onChange={(e) => update('constraints', e.target.value)}
            fill
          />
          <TextArea
            label={labels.structure}
            placeholder={labels.structurePlaceholder}
            value={prompt.structure}
            onChange={(e) => update('structure', e.target.value)}
            fill
          />
          <TextArea
            label={labels.examples}
            placeholder={labels.examplesPlaceholder}
            value={prompt.examples}
            onChange={(e) => update('examples', e.target.value)}
            fill
          />
        </div>
        <div className="flex justify-end gap-3 pt-2 shrink-0">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button onClick={handleSave} disabled={saving}>
            {saving ? 'Saving...' : 'Save Prompt'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
