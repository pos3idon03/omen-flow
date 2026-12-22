import { useId } from 'react';
import { ArrowDown, ArrowUp, Plus, Trash2 } from 'lucide-react';
import Button from '../shared/Button';
import Input from '../shared/Input';
import Select from '../shared/Select';
import StepSelect, { type NextSteps } from './StepSelect';
import { rulesOf, valueProblem } from '../../utils/flowHelpers';
import type { RouterConfig, RuleCondition, RuleOperator } from '../../types/node';

const OPERATORS: { value: RuleOperator; label: string }[] = [
  { value: 'equals', label: 'is' },
  { value: 'contains', label: 'contains' },
  { value: 'greater_than', label: 'is more than' },
  { value: 'less_than', label: 'is less than' },
];

const NEW_RULE: RuleCondition = { field: '', operator: 'contains', value: '', target: '' };
const CHOOSE = 'Choose a step';
const ICON_BUTTON = 'p-2 rounded text-spotify-silver hover:text-spotify-white disabled:opacity-40';

interface RuleRouterFieldsProps extends NextSteps {
  config: RouterConfig;
  updateConfig: (key: string, value: unknown) => void;
}

/** An ordered list of rules that reads like sentences. The first one that fits chooses the next step. */
export default function RuleRouterFields({ config, updateConfig, ...next }: RuleRouterFieldsProps) {
  const errorId = useId();
  const rules = rulesOf(config);
  const save = (conditions: RuleCondition[]) => updateConfig('conditions', conditions);
  const change = (index: number, updates: Partial<RuleCondition>) =>
    save(rules.map((rule, i) => (i === index ? { ...rule, ...updates } : rule)));
  const moveDown = (index: number) =>
    save([...rules.slice(0, index), rules[index + 1], rules[index], ...rules.slice(index + 2)]);

  return (
    <div className="space-y-4">
      <p className="text-xs text-spotify-silver">
        The rules are checked from top to bottom, and the first one that fits chooses the next step. Name a field when
        the step before gives JSON, as a Code step does. Leave it empty to look at the whole text.
      </p>
      {!rules.length && Object.keys(config.rules ?? {}).length > 0 && (
        <p className="text-sm text-spotify-white">This step still uses old rules. Rules you add here replace them.</p>
      )}
      <ol className="space-y-2" aria-label="Rules">
        {rules.map((rule, i) => {
          const n = `Rule ${i + 1}`;
          const problem = valueProblem(rule);
          return (
            <li key={i} className="flex flex-wrap items-start gap-2 rounded-lg border border-spotify-gray p-3 text-sm text-spotify-silver">
              <span className="py-2">If</span>
              <div className="w-40">
                <Input aria-label={`${n}: field`} placeholder="the whole text" value={rule.field} onChange={(e) => change(i, { field: e.target.value })} />
              </div>
              <div className="w-36">
                <Select
                  aria-label={`${n}: comparison`}
                  value={rule.operator}
                  onChange={(e) => change(i, { operator: e.target.value as RuleOperator })}
                  options={OPERATORS}
                />
              </div>
              <div className="w-36">
                <Input
                  aria-label={`${n}: value`}
                  placeholder="value"
                  value={String(rule.value ?? '')}
                  onChange={(e) => change(i, { value: e.target.value })}
                  aria-invalid={!!problem}
                  aria-describedby={problem ? `${errorId}-${i}` : undefined}
                />
                {problem && <p id={`${errorId}-${i}`} className="mt-1 text-xs text-amber-400">{problem}</p>}
              </div>
              <span className="py-2">→ go to</span>
              <div className="w-52">
                <StepSelect {...next} aria-label={`${n}: next step`} empty={CHOOSE} value={rule.target} onChange={(id) => change(i, { target: id ?? '' })} />
              </div>
              <div className="ml-auto flex">
                <button type="button" aria-label={`Move rule ${i + 1} up`} disabled={i === 0} onClick={() => moveDown(i - 1)} className={ICON_BUTTON}>
                  <ArrowUp size={16} />
                </button>
                <button type="button" aria-label={`Move rule ${i + 1} down`} disabled={i === rules.length - 1} onClick={() => moveDown(i)} className={ICON_BUTTON}>
                  <ArrowDown size={16} />
                </button>
                <button type="button" aria-label={`Remove rule ${i + 1}`} onClick={() => save(rules.filter((_, at) => at !== i))} className={ICON_BUTTON}>
                  <Trash2 size={16} />
                </button>
              </div>
            </li>
          );
        })}
      </ol>
      <Button type="button" size="sm" variant="secondary" onClick={() => save([...rules, NEW_RULE])}>
        <Plus size={14} /> Add rule
      </Button>
      <div className="flex flex-wrap items-start gap-2 border-t border-spotify-gray pt-4 text-sm text-spotify-silver">
        <span className="py-2">Otherwise →</span>
        <div className="w-52">
          <StepSelect {...next} aria-label="Otherwise: next step" empty={CHOOSE} value={config.otherwise_route} onChange={(id) => updateConfig('otherwise_route', id)} />
        </div>
      </div>
    </div>
  );
}
