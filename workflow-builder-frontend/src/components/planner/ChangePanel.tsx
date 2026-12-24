import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { History, X } from 'lucide-react';
import { deleteWorkflowPlannerConversation, listWorkflowPlannerConversations } from '../../api/workflowPlanner';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { useWorkflowPlanner } from '../../hooks/useWorkflowPlanner';
import type { WorkflowPlannerLine } from '../../types/workflowPlanner';
import { recall, remember } from '../../utils/tabMemory';
import Button from '../shared/Button';
import ChangesList from './ChangesList';
import PlannerChat from './PlannerChat';
import PlannerExamples from './PlannerExamples';
import PlannerProblems from './PlannerProblems';
import PlannerSidebar from './PlannerSidebar';

const EXAMPLES = [
  'Make the texts shorter and friendlier.',
  'Ask me for an approval before anything is sent.',
  'Add a step that makes an image for the text.',
];
const REST = 'Which of these changes are still open?';
const AGAIN = 'Make the list again for the workflow as it is now.';

/** What this tab keeps of the panel of a workflow: it is there again after a reload and after a step was opened. */
interface Kept {
  isOpen: boolean;
  conversationId: string | null;
  /** What is in the box and was not sent. */
  draft: string;
  /** The change from which a step was opened, and which of its buttons it was. */
  from: { messageId: string; index: number; nth: number } | null;
}
const keyOf = (workflowId: string) => `change-with-ai:${workflowId}`;

export const wasOpen = (workflowId: string) => !!recall<Kept>(keyOf(workflowId)).isOpen;
export const keepOpen = (workflowId: string, isOpen: boolean) => remember<Kept>(keyOf(workflowId), { isOpen });

interface ChangePanelProps {
  workflowId: string;
  workflowName: string;
  /** The person has just opened it. */
  hasFocus: boolean;
  onClose: () => void;
  onOpenStep: (nodeId: string, tab: string | null, field: string | null) => void;
}

/** A chat about the workflow in the editor. The planner says what to change where, and the person changes it. */
export default function ChangePanel({ workflowId, workflowName, hasFocus, onClose, onOpenStep }: ChangePanelProps) {
  const key = keyOf(workflowId);
  const [conversationId, setConversationId] = useState(() => recall<Kept>(key).conversationId ?? null);
  const [from, setFrom] = useState(() => recall<Kept>(key).from ?? null);
  const [listKey, setListKey] = useState(0);
  /** Beside an open conversation the others take room only when they are asked for. */
  const [isListOpen, setListOpen] = useState(false);
  const chatRef = useRef<HTMLDivElement>(null);

  const open = (id: string | null) => {
    setListOpen(false);
    setConversationId(id);
    remember<Kept>(key, { conversationId: id });
  };
  const [draft] = useState(() => recall<Kept>(key).draft);
  const { chat, send, doing } = useWorkflowPlanner(conversationId, (id) => {
    open(id);
    setListKey((now) => now + 1);
  }, workflowId, draft);
  useEffect(() => remember<Kept>(key, { draft: chat.input }), [key, chat.input]);
  useFocusAfterQuestion(chat.running, false, chatRef);
  const list = useCallback(() => listWorkflowPlannerConversations(workflowId), [workflowId]);
  const boxRef = useCallback((box: HTMLTextAreaElement | null) => {
    if (hasFocus) box?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when it is opened
  }, []);

  const latest = chat.messages.filter(({ changes }) => changes).pop();

  const belowAnswer = (line: WorkflowPlannerLine) => {
    const { id = '', changes, problems } = line;
    if (!changes) return problems && <PlannerProblems problems={problems} />;
    const all = (
      <ChangesList
        key={id}
        changes={changes}
        workflowName={workflowName}
        conversationId={conversationId}
        messageId={id}
        isLatest={line === latest}
        startAt={from?.messageId === id ? from : undefined}
        onStarted={() => {
          setFrom(null);
          remember<Kept>(key, { from: null });
        }}
        onOpenStep={(nodeId, tab, field, at) => {
          remember<Kept>(key, { from: { messageId: id, ...at } });
          onOpenStep(nodeId, tab, field);
        }}
        onAskForRest={() => send(REST)}
        onAskAgain={() => send(AGAIN)}
        isBusy={chat.running}
      />
    );
    return line === latest ? all : <Older count={changes.items.length}>{all}</Older>;
  };

  return (
    <aside
      aria-label="Change with AI"
      className="flex h-full w-full shrink-0 flex-col border-l border-line bg-canvas max-lg:absolute max-lg:inset-0 max-lg:z-40 lg:w-[400px] 2xl:w-[480px]"
    >
      <div className="flex items-center justify-between border-b border-line bg-surface px-4 py-2">
        <h2 className="flex-1 text-sm font-semibold text-ink">Change with AI</h2>
        {conversationId && (
          <Button size="sm" variant="ghost" aria-expanded={isListOpen} onClick={() => setListOpen(!isListOpen)}>
            <History size={14} aria-hidden /> Conversations
          </Button>
        )}
        <button type="button" onClick={onClose} aria-label="Close Change with AI" className="rounded-sm p-1 text-ink-subtle hover:text-ink">
          <X size={16} aria-hidden />
        </button>
      </div>
      {(isListOpen || !conversationId) && (
        <PlannerSidebar
          activeConversationId={conversationId}
          onSelect={open}
          onNewChat={() => open(null)}
          refreshKey={listKey}
          list={list}
          remove={deleteWorkflowPlannerConversation}
          isOnTop
        />
      )}
      <div ref={chatRef} className="min-h-0 flex-1 p-2">
        <PlannerChat
          chat={chat}
          title="Planner"
          doing={doing}
          onSend={() => send()}
          sendLabel="Send"
          boxLabel="What to change"
          placeholder="Say what to change..."
          boxRef={boxRef}
          isLarge
          isWide={({ changes }) => !!changes}
          belowAnswer={belowAnswer}
          empty={(
            <PlannerExamples
              about="Say what should be different. You get a list of what to change and where, and you make the changes yourself or create a changed copy. The planner reads the workflow as it is saved."
              examples={EXAMPLES}
              onChoose={(text) => {
                chat.setInput(text);
                chatRef.current?.querySelector('textarea')?.focus();
              }}
            />
          )}
        />
      </div>
    </aside>
  );
}

/** A list whose place a newer one has taken. */
function Older({ count, children }: { count: number; children: ReactNode }) {
  const [isShown, setShown] = useState(false);
  return (
    <>
      <button
        type="button"
        aria-expanded={isShown}
        onClick={() => setShown(!isShown)}
        className="mt-1 rounded-sm text-xs font-medium text-accent-ink hover:underline"
      >
        {isShown ? 'Hide' : 'Show'} the older list ({count} {count === 1 ? 'change' : 'changes'})
      </button>
      {isShown && children}
    </>
  );
}
