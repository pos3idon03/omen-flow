import { useCallback, useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { useFocusAfterQuestion } from '../../hooks/useFocusAfterQuestion';
import { latestOf, useSoulAgent } from '../../hooks/useSoulAgent';
import type { SoulFields, SoulKey } from '../../types/settings';
import PlannerChat from '../planner/PlannerChat';
import SoulProposalList from './SoulProposalList';

interface SoulAgentPanelProps {
  form: SoulFields;
  /** When it is closed, the conversation and the ticks stay. */
  isOpen: boolean;
  onClose: () => void;
  /** Saves these texts and writes them into the form. */
  onSave: (texts: Partial<SoulFields>) => Promise<void>;
}

/** A chat that asks about the company and proposes texts for the SOUL description. */
export default function SoulAgentPanel({ form, isOpen, onClose, onSave }: SoulAgentPanelProps) {
  const { chat, send, noteSaved, timesSaved, leftOut, toggle } = useSoulAgent(form);
  const [isSaving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState('');
  const boxRow = useRef<HTMLElement | null>(null);
  useFocusAfterQuestion(chat.running, false, boxRow);
  const latest = latestOf(chat.messages);
  const boxRef = useCallback((box: HTMLTextAreaElement | null) => {
    boxRow.current = box?.parentElement ?? null;
    box?.focus({ preventScroll: true });
  }, []);
  // The button that was pressed is gone or switched off then.
  useEffect(() => {
    if (timesSaved > 0) boxRow.current?.querySelector('textarea')?.focus({ preventScroll: true });
  }, [timesSaved]);

  const approve = async (keys: SoulKey[]) => {
    if (isSaving || chat.running) return;
    const before = Object.fromEntries(keys.map((key) => [key, form[key]]));
    setSaving(true);
    setSaveError('');
    try {
      await onSave(Object.fromEntries(keys.map((key) => [key, latest!.proposal!.texts[key]])));
      noteSaved(before);
    } catch (err) {
      setSaveError((err as Error).message);
    }
    setSaving(false);
  };

  const say = () => {
    if (isSaving) return;
    setSaveError('');
    void send();
  };
  const last = chat.messages[chat.messages.length - 1];

  if (!isOpen) return null;
  return (
    <aside
      aria-label="Soul Agent"
      className="flex flex-col bg-canvas max-lg:fixed max-lg:inset-0 max-lg:z-40 lg:sticky lg:top-0 lg:h-[calc(100dvh-13rem)] lg:w-[400px] lg:shrink-0 lg:rounded-lg lg:border lg:border-line 2xl:w-[480px]"
    >
      <div className="flex items-center justify-between gap-2 px-4 pt-2">
        <p className="text-xs text-ink-muted">This conversation is not stored. It is gone when you leave this page.</p>
        <button type="button" onClick={onClose} aria-label="Close Soul Agent" className="rounded-sm p-1 text-ink-subtle hover:text-ink">
          <X size={16} aria-hidden />
        </button>
      </div>
      <p role="status" className="sr-only">{timesSaved > 0 && last.isOfPage && last.content}</p>
      <div className="min-h-0 flex-1 p-2">
        <PlannerChat
          chat={chat}
          title="Soul Agent"
          doing=""
          // The box is not switched off while it saves: that would scroll away from the button and its error.
          onSend={say}
          sendLabel="Send"
          boxLabel="Message to the Soul Agent"
          placeholder="Answer, or say what to change..."
          boxRef={boxRef}
          isLarge
          isWide={({ proposal }) => !!proposal}
          belowAnswer={(line) => line.proposal && (
            <SoulProposalList
              proposal={line.proposal}
              form={form}
              isLatest={line === latest}
              leftOut={leftOut}
              onToggle={toggle}
              onApprove={(keys) => void approve(keys)}
              isSaving={isSaving}
              isBusy={chat.running}
              saveError={saveError}
            />
          )}
        />
      </div>
    </aside>
  );
}
