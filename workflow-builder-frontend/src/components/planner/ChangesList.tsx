import { useEffect, useId, useRef, useState } from 'react';
import { useReactFlow } from '@xyflow/react';
import { AlertTriangle, ArrowRight, Locate } from 'lucide-react';
import { fingerprintOf } from '../../api/workflowPlanner';
import { useFlowStore } from '../../stores/flowStore';
import { NODE_TYPE_LABELS, type NodeResponse } from '../../types/node';
import type { ChangeItem, Changes } from '../../types/workflowPlanner';
import { recall, remember } from '../../utils/tabMemory';
import { VisibleText } from '../shared/ActionArguments';
import Button from '../shared/Button';
import ChangedCopy from './ChangedCopy';
import ChangedText from './ChangedText';
import CopyButton from './CopyButton';
import StepModelLine from './StepModelLine';

const TABS: Record<string, string> = {
  general: 'General', llm: 'LLM', prompt: 'Prompt', skills: 'Skills', knowledge: 'Knowledge', templates: 'Templates / Artifacts',
  config: 'Config',
};
const isCode = (key: string | null) => key === 'code' || key === 'sample_input';
/** What a person does with a field that is to have no value. */
const EMPTIED: Record<string, string> = {
  rules: 'Remove this rule.',
  tools: 'Choose none.',
  knowledge_store: 'Choose none.',
  templates: 'Choose none.',
  logo_placement: 'Choose bottom right and small.',
  makes: 'Choose the system default model.',
  shared_agent: 'Choose "None: this step has settings of its own".',
};
const emptiedOf = (key: string | null) => EMPTIED[key ?? ''] ?? 'Empty this field.';
const HOW_IT_DECIDES: Record<string, string> = { rule_decision: 'By rule', model_decision: 'By decision model' };

const arrowOf = ({ details }: ChangeItem) => (details && !Array.isArray(details) ? details : { from: '', to: '', condition: null });
const fieldsOf = ({ details }: ChangeItem) => (Array.isArray(details) ? details : []);

function titleOf(item: ChangeItem): string {
  const { action, step, node_type, tab, field } = item;
  const { from, to } = arrowOf(item);
  switch (action) {
    case 'change_workflow': return `On the Workflows page, rename this workflow: field ${field}`;
    case 'add_step': return `Add a new step: ${node_type ? NODE_TYPE_LABELS[node_type] : 'Step'} '${step}'`;
    case 'add_arrow': return `Draw an arrow from '${from}' to '${to}'`;
    case 'remove_arrow': return `Delete the arrow from '${from}' to '${to}'`;
    case 'remove_step': return `Delete the step '${step}'`;
    default: return `In step '${step}', tab ${TABS[tab ?? ''] ?? tab}, field ${field}`;
  }
}

/** How it is done on the canvas. `isThere`: the step that is new has been added. */
function howTo(item: ChangeItem, isThere: boolean): string {
  const { from, to, condition } = arrowOf(item);
  switch (item.action) {
    case 'add_step': {
      const decides = HOW_IT_DECIDES[item.kind ?? ''];
      const choose = decides ? ` There, in the tab Config, under "How it decides", choose "${decides}".` : '';
      const fill = fieldsOf(item).some(({ key }) => key !== 'name');
      if (isThere) return `The step is there. Open it${fill ? ', fill in these fields' : ''} and save it.${choose}`;
      const kind = item.node_type ? NODE_TYPE_LABELS[item.node_type] : 'the kind';
      return `Press ${kind} in the list at the left${item.kind === 'agent' ? ', then Create New' : ''}. Write only its name and press Add Node. `
        + `Then open it from here${fill ? ' and fill in the other fields' : ''}.${choose}`;
    }
    case 'add_arrow': {
      let dot = `at the bottom of '${from}'`;
      if (condition === 'approved') dot = `below "Approved" of '${from}'`;
      if (condition === 'rejected') dot = `beside "Rejected" of '${from}'`;
      return `Drag from the dot ${dot} to the dot at the top of '${to}'.`;
    }
    case 'remove_arrow': return `Click the arrow${condition ? ` for "${condition}"` : ''} on the canvas and press Backspace.`;
    case 'remove_step': return 'Click it on the canvas, then press Delete at the right.';
    default: return '';
  }
}

/** A step or an arrow that is deleted on the canvas is gone there before the server has done it. */
const SAVED_AFTER = 500;

/** The steps and arrows on the canvas, without their places. */
const useCanvas = () => useFlowStore(({ nodes, edges }) => [...nodes, ...edges].map(({ id }) => id).join());

/**
 * Whether the workflow is saved otherwise than the changes know it. Looked for when the list opens, when the person
 * comes back, and when the canvas beside it was edited.
 */
function useHasChanged({ workflow_id, base }: Changes, isLatest: boolean): boolean {
  const [hasChanged, setChanged] = useState(false);
  const canvas = useCanvas();
  const seenCanvas = useRef(canvas);
  useEffect(() => {
    if (!isLatest) return;
    let isHere = true;
    const look = () => {
      if (document.visibilityState !== 'visible') return;
      // Without an answer nothing is said: the next message reads the workflow anyway.
      fingerprintOf(workflow_id).then((now) => isHere && setChanged(now !== base), () => {});
    };
    const isEdited = seenCanvas.current !== canvas;
    seenCanvas.current = canvas;
    const later = setTimeout(look, isEdited ? SAVED_AFTER : 0);
    document.addEventListener('visibilitychange', look);
    return () => {
      isHere = false;
      clearTimeout(later);
      document.removeEventListener('visibilitychange', look);
    };
  }, [workflow_id, base, isLatest, canvas]);
  return hasChanged;
}

/** Which button of an item has opened a step. */
interface Place {
  index: number;
  nth: number;
}

interface ItemProps {
  item: ChangeItem;
  number: number;
  isDone: boolean;
  onDone: () => void;
  onOpen: (nodeId: string, tab: string | null, field: string | null, nth: number) => void;
}

function Item({ item, number, isDone, onDone, onOpen }: ItemProps) {
  const titleId = useId();
  const { fitView } = useReactFlow();
  const { action, step, tab, key, before, after, why } = item;
  // A step that is new has no id in the list: it is found by its name, when only one has it.
  const namesakes = useFlowStore(({ nodes }) => (item.node_id || action === 'change_workflow'
    ? '' : nodes.filter(({ data }) => (data.apiData as NodeResponse).name === step).map(({ id }) => id).join()));
  const nodeId = item.node_id ?? (namesakes.includes(',') ? null : namesakes || null);
  const isOnCanvas = useFlowStore(({ nodes }) => nodes.some(({ id }) => id === nodeId));
  const isText = action === 'change' || action === 'change_workflow';
  const isThere = !!nodeId;
  const isStepNew = !isThere && (action === 'add_step' || action === 'change');
  const how = howTo(item, isThere);
  // Its name is there already when the step is.
  const fields = fieldsOf(item).filter((field) => !isThere || field.key !== 'name');

  const showOnCanvas = () => {
    const { nodes, onNodesChange, selectNode } = useFlowStore.getState();
    onNodesChange(nodes.map(({ id }) => ({ type: 'select', id, selected: id === nodeId })));
    // Its panel would cover it on a small page.
    selectNode(null);
    const isStill = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    void fitView({ nodes: [{ id: nodeId! }], maxZoom: 1, duration: isStill ? 0 : 300 });
  };
  const openButton = (at: string | null, field: string | null, nth: number, describedBy: string) => (
    <Button size="sm" variant="secondary" data-open onClick={() => onOpen(nodeId!, at, field, nth)} aria-describedby={describedBy}>
      Open this step <ArrowRight size={12} aria-hidden />
    </Button>
  );

  return (
    <li className="rounded-md border border-line bg-surface p-3">
      <div className="flex items-start gap-3">
        <h4 id={titleId} className={`min-w-0 flex-1 break-words text-sm font-semibold ${isDone ? 'text-ink-muted' : 'text-ink'}`}>
          {number}. <VisibleText text={titleOf(item)} />
        </h4>
        <label className="flex shrink-0 cursor-pointer items-center gap-1.5 text-xs text-ink-muted">
          <input type="checkbox" checked={isDone} onChange={onDone} aria-describedby={titleId} className="h-4 w-4 accent-accent" />
          Done
        </label>
      </div>
      {/* What is ticked needs no room any more. */}
      {!isDone && (
        <>
          {why && <p className="mt-1 break-words text-sm text-ink-muted"><VisibleText text={why} /></p>}
          {how && <p className="mt-1 break-words text-sm text-ink"><VisibleText text={how} /></p>}
          {isStepNew && namesakes && (
            <p className="mt-1 break-words text-sm text-ink">
              Several steps are called '<VisibleText text={step} />'. Give each its own name, then you can open this one from here.
            </p>
          )}
          {isStepNew && !namesakes && action === 'change' && (
            <p className="mt-1 break-words text-sm text-ink">Add the step '<VisibleText text={step} />' first.</p>
          )}
          {isText && <ChangedText before={before} after={after} emptied={emptiedOf(key)} isMono={isCode(key)} />}
          {fields.map(({ tab: at, key: fieldKey, field: label, value }, index) => (
            <div key={index} className="mt-3 border-t border-line pt-2">
              <p id={`${titleId}-${index}`} className="text-xs font-medium text-ink-subtle">Tab {TABS[at] ?? at}, field {label}</p>
              {value === null ? <p className="mb-1.5 mt-0.5 text-sm text-ink-muted">{emptiedOf(fieldKey)}</p> : (
                <p tabIndex={value.length > 400 ? 0 : undefined} className={`mb-1.5 mt-0.5 max-h-72 overflow-auto whitespace-pre-wrap break-words text-ink ${isCode(fieldKey) ? 'font-mono text-xs' : 'text-sm'}`}>
                  <VisibleText text={value} />
                </p>
              )}
              <div className="flex flex-wrap items-center gap-2 empty:hidden">
                {value && <CopyButton text={value} describedBy={`${titleId}-${index}`} />}
                {isThere && openButton(at, fieldKey, index, `${titleId}-${index}`)}
              </div>
            </div>
          ))}
          <div className="mt-2 flex flex-wrap items-center gap-2 empty:hidden">
            {isText && after && <CopyButton text={after} describedBy={titleId} />}
            {action === 'change' && isThere && openButton(tab, key, 0, titleId)}
            {action === 'add_step' && isThere && !fields.length && openButton('config', null, 0, titleId)}
            {/* On a narrow page this list covers the canvas. */}
            {isOnCanvas && (
              <Button size="sm" variant="ghost" className="max-lg:hidden" onClick={showOnCanvas} aria-describedby={titleId}>
                <Locate size={12} aria-hidden /> Show on canvas
              </Button>
            )}
          </div>
        </>
      )}
    </li>
  );
}

interface ChangesListProps {
  changes: Changes;
  workflowName: string;
  /** Where the ticks of the person are kept. */
  conversationId: string | null;
  messageId: string;
  /** Another list has taken the place of an older one. */
  isLatest: boolean;
  /** The change from which the person comes back. */
  startAt?: Place;
  onStarted: () => void;
  onOpenStep: (nodeId: string, tab: string | null, field: string | null, at: Place) => void;
  onAskForRest: () => void;
  /** For a new list, because the workflow is not as this one knows it. */
  onAskAgain: () => void;
  /** The planner is at work. */
  isBusy: boolean;
}

/** What a person changes in a saved workflow, in the order in which it can be done. Nothing here changes it. */
export default function ChangesList({
  changes, workflowName, conversationId, messageId, isLatest, startAt, onStarted, onOpenStep, onAskForRest, onAskAgain, isBusy,
}: ChangesListProps) {
  const { items, claims, notes, models } = changes;
  const key = `changes-done:${conversationId}`;
  const [done, setDone] = useState<number[]>(() => recall<Record<string, number[]>>(key)[messageId] ?? []);
  const hasChanged = useHasChanged(changes, isLatest);
  const listRef = useRef<HTMLOListElement>(null);

  useEffect(() => {
    if (!startAt) return;
    const item = listRef.current?.children[startAt.index];
    const button = item?.querySelectorAll<HTMLElement>('[data-open]')[startAt.nth];
    // A new step has many fields: then the one that was filled in.
    if (startAt.nth) button?.scrollIntoView({ block: 'center' });
    else item?.scrollIntoView({ block: 'start' });
    button?.focus({ preventScroll: true });
    onStarted();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once, when the list is there
  }, []);

  const toggle = (index: number) => {
    const next = done.includes(index) ? done.filter((other) => other !== index) : [...done, index];
    setDone(next);
    remember<Record<string, number[]>>(key, { [messageId]: next });
  };

  return (
    <div className="mt-3 space-y-3">
      {hasChanged && (
        <div role="status" className="rounded-md border border-line bg-accent-soft p-3 text-sm text-ink">
          <p>The workflow has changed since this list was made. That is normal while you work through it.</p>
          <Button size="sm" variant="secondary" className="mt-2" onClick={onAskForRest} disabled={isBusy}>Ask what is still open</Button>
        </div>
      )}
      {claims.length > 0 && (
        <div className="rounded-md border border-warning/40 bg-warning-soft p-3 text-sm text-ink">
          <h4 className="flex items-center gap-1.5 font-semibold text-warning"><AlertTriangle size={14} aria-hidden /> Check this first</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4">
            {claims.map(({ text }, index) => <li key={index} className="break-words"><VisibleText text={text} /></li>)}
          </ul>
        </div>
      )}
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-xs text-ink-muted">
        <p>In this workflow you make the changes yourself. Save each step.</p>
        <p className="tabular-nums">{done.length} of {items.length} ticked</p>
      </div>
      {isLatest && conversationId && (
        <ChangedCopy
          changes={changes}
          workflowName={workflowName}
          conversationId={conversationId}
          messageId={messageId}
          onAskAgain={onAskAgain}
          isBusy={isBusy}
        />
      )}
      <ol ref={listRef} aria-label="Changes" className="space-y-2">
        {items.map((item, index) => (
          <Item
            key={index}
            item={item}
            number={index + 1}
            isDone={done.includes(index)}
            onDone={() => toggle(index)}
            onOpen={(nodeId, tab, field, nth) => onOpenStep(nodeId, tab, field, { index, nth })}
          />
        ))}
      </ol>
      {models.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-ink">Models for images and videos</h4>
          {models.map((model) => <StepModelLine key={model.step} model={model} isNamed />)}
        </div>
      )}
      {notes.length > 0 && (
        <div>
          <h4 className="text-sm font-semibold text-ink">Good to know</h4>
          <ul className="mt-1 list-disc space-y-1 pl-4 text-sm text-ink-muted marker:text-ink-subtle">
            {notes.map((note, index) => <li key={index} className="break-words">{note}</li>)}
          </ul>
        </div>
      )}
    </div>
  );
}
