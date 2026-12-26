import { useState } from 'react';
import { setApproval } from '../../api/agents';
import { useOnce } from '../../hooks/useOnce';
import { useIsAdmin } from '../../hooks/useRole';
import { useUIStore } from '../../stores/uiStore';
import type { StandaloneAgent } from '../../types/agent';
import { askFirst } from '../shared/askFirst';
import Button from '../shared/Button';
import DraftModal from './DraftModal';

const DRAFT = {
  draft: 'You see a draft. No workflow and no chat of others uses it yet.',
  waiting: 'You see a draft that waits for approval. Changing it means asking again.',
  sent_back: 'You see a draft that was sent back. Open the changes to read why.',
};

interface PublishingBarProps {
  agent: StandaloneAgent;
  /** Steps of workflows that always have what is published. */
  followers: number;
  onChanged: (agent: StandaloneAgent, isDiscarded: boolean) => void;
}

/** When a change of this agent takes effect, and for whom. */
export default function PublishingBar({ agent, followers, onChanged }: PublishingBarProps) {
  const isAdmin = useIsAdmin();
  const addToast = useUIStore((s) => s.addToast);
  const { once, busy } = useOnce();
  const [isOpen, setIsOpen] = useState(false);

  const change = (needsApproval: boolean) => once('approval', async () => {
    if (!await askFirst(needsApproval ? {
      title: 'Require approval for this agent?',
      text: 'What is saved from now on stays a draft until another person approves it. Only an Admin can turn this off.',
      action: 'Require approval',
    } : {
      title: 'Stop requiring approval?',
      text: 'What anybody saves then takes effect at once. A draft that is there stays one until it is published.',
      action: 'Stop',
      danger: true,
    })) return;
    try {
      onChanged(await setApproval(agent.id, needsApproval), false);
    } catch (err) {
      addToast((err as Error).message, 'error');
    }
  });

  const steps = `${followers} workflow step${followers === 1 ? '' : 's'}`;
  const isLive = !agent.needs_approval && !agent.draft_state;
  let said = 'Changes take effect as soon as they are saved.';
  if (agent.draft_state) said = DRAFT[agent.draft_state];
  else if (agent.needs_approval) said = 'Changes stay a draft until another person approves them.';

  return (
    <div
      role="status"
      className={`mb-4 flex flex-wrap items-center gap-3 rounded-lg p-3 text-sm ${
        agent.draft_state || (isLive && followers > 0) ? 'bg-warning-soft text-warning' : 'bg-surface-sunken text-ink-muted'
      }`}
    >
      <p className="min-w-0 flex-1">
        {said}
        {followers > 0 && ` ${isLive ? 'They reach' : 'Once published, it reaches'} ${steps} at once.`}
      </p>
      {agent.draft_state && <Button size="sm" onClick={() => setIsOpen(true)}>See changes</Button>}
      {!agent.needs_approval && (
        <Button size="sm" variant="secondary" disabled={busy.has('approval')} onClick={() => void change(true)}>Require approval</Button>
      )}
      {agent.needs_approval && isAdmin && (
        <Button size="sm" variant="ghost" disabled={busy.has('approval')} onClick={() => void change(false)}>Stop requiring approval</Button>
      )}
      {isOpen && <DraftModal agent={agent} onClose={() => setIsOpen(false)} onChanged={onChanged} />}
    </div>
  );
}
