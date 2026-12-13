import { ShieldCheck, X, Slack } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useChatStore } from '../../stores/chatStore';
import type { ChatMessage } from '../../types/chat';
import { isAboutTool } from '../../utils/actionReview';
import Button from '../shared/Button';

const EXTERNAL_CHANNELS: Record<string, { label: string; icon: typeof Slack; waitText: string }> = {
  approvals_page: { label: 'Approvals Page', icon: ShieldCheck, waitText: 'The content has been sent for approval.' },
  slack: { label: 'Slack', icon: Slack, waitText: 'Waiting for a response in Slack.' },
};

/** What can be done about the open question of a conversation, besides typing an answer. */
export default function InterruptPrompt({ message }: { message: ChatMessage }) {
  const decide = useChatStore((s) => s.decideInterrupt);
  const reload = useChatStore((s) => s.reloadInterrupt);
  const { question, interruptType: type, interruptNode: node } = message;

  const channel = message.notificationChannel ? EXTERNAL_CHANNELS[message.notificationChannel] : undefined;
  if (channel) {
    const Icon = channel.icon;
    return (
      <div className="mx-2 my-3 rounded-xl border border-purple-300 bg-purple-100 p-4">
        {node && (
          <p className="mb-1 text-[10px] font-medium uppercase tracking-wider !text-black/70">{node}</p>
        )}
        <div className="flex items-center gap-2 mb-2">
          <Icon size={16} className="!text-black" aria-hidden />
          <p className="text-sm font-medium !text-black">Approval requested via {channel.label}</p>
        </div>
        <p className="mt-3 text-xs !text-black/80">
          {channel.waitText} The workflow will resume automatically once resolved.
        </p>
        <Link to="/approvals" className="mt-3 inline-block text-xs font-medium underline !text-black hover:opacity-80">
          Open approvals page
        </Link>
      </div>
    );
  }

  const aboutTool = isAboutTool(question?.metadata);
  if (!aboutTool && type !== 'input' && type !== 'gate') return null;

  // Nobody approves what is not on the screen: the server has to say it again after a reload.
  const isShown = !!question?.id && (!aboutTool || !!question.metadata?.content_preview?.args);
  return (
    <div className="mx-2 my-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
      <p className="mb-3 text-sm text-amber-900">
        {isShown ? 'Review the content above and choose an action.' : 'This has to be loaded again before it can be approved.'}
        {!aboutTool && ' You can also type what should change.'}
      </p>
      <div className="flex gap-2 flex-wrap">
        {isShown ? (
          <Button onClick={() => decide('approved')}>
            <ShieldCheck size={14} aria-hidden /> Approve
          </Button>
        ) : (
          <Button variant="secondary" onClick={reload}>Show it again</Button>
        )}
        <Button variant="danger" onClick={() => decide('rejected')}>
          <X size={14} aria-hidden /> Reject
        </Button>
      </div>
    </div>
  );
}
