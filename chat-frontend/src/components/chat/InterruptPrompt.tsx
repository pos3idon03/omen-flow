import { useState } from 'react';
import { ShieldCheck, X, Send, Slack, Pencil } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useChatStore } from '../../stores/chatStore';

interface InterruptPromptProps {
  prompt: string;
  nodeName?: string;
  content?: string;
  interruptType?: string;
  notificationChannel?: string;
}

const EXTERNAL_CHANNELS: Record<string, { label: string; icon: typeof Slack; waitText: string }> = {
  approvals_page: { label: 'Approvals Page', icon: ShieldCheck, waitText: 'The content has been sent for approval.' },
  slack: { label: 'Slack', icon: Slack, waitText: 'Waiting for a response in Slack.' },
};

export default function InterruptPrompt({ prompt, nodeName, content, interruptType, notificationChannel }: InterruptPromptProps) {
  const [customInput, setCustomInput] = useState('');
  const [editMode, setEditMode] = useState(false);
  const resumeInterrupt = useChatStore((s) => s.resumeInterrupt);

  const externalChannel = notificationChannel ? EXTERNAL_CHANNELS[notificationChannel] : undefined;
  const isApproval = interruptType === 'input' || interruptType === 'guard' || interruptType === 'gate' || prompt.startsWith('[Approval Required]');

  const handleApprove = () => resumeInterrupt('approved');
  const handleReject = () => resumeInterrupt('rejected');
  const handleEdit = () => {
    const trimmed = customInput.trim();
    if (trimmed) resumeInterrupt(`edit: ${trimmed}`);
  };
  const handleCustom = () => {
    const trimmed = customInput.trim();
    if (trimmed) resumeInterrupt(trimmed);
  };

  if (externalChannel) {
    const Icon = externalChannel.icon;
    return (
      <div className="mx-2 my-3 rounded-xl border border-purple-300 bg-purple-100 p-4">
        {nodeName && (
          <p className="mb-1 text-[10px] font-medium uppercase tracking-wider !text-black/70">
            {nodeName}
          </p>
        )}
        <div className="flex items-center gap-2 mb-2">
          <Icon size={16} className="!text-black" />
          <p className="text-sm font-medium !text-black">
            Approval requested via {externalChannel.label}
          </p>
        </div>
        <p className="mt-3 text-xs !text-black/80">
          {externalChannel.waitText} The workflow will resume automatically once resolved.
        </p>
        {notificationChannel === 'approvals_page' && (
          <Link
            to="/approvals"
            className="mt-3 inline-block text-xs font-medium underline !text-black hover:opacity-80"
          >
            Open approvals page
          </Link>
        )}
      </div>
    );
  }

  if (isApproval) {
    return (
      <div className="mx-2 my-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
        <p className="mb-3 text-xs font-medium text-amber-800">
          Review the content above and choose an action:
        </p>

        {editMode ? (
          <div className="space-y-2">
            <textarea
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
              placeholder="Describe what changes you'd like (e.g., 'add resistant bands', 'lower the budget to 30k')..."
              rows={3}
              className="spotify-input w-full text-sm py-2 resize-none"
            />
            <div className="flex gap-2">
              <button
                onClick={handleEdit}
                disabled={!customInput.trim()}
                className="flex items-center gap-1.5 rounded-lg bg-amber-500 px-4 py-2 text-sm font-medium
                  text-white hover:brightness-110 active:scale-95
                  disabled:opacity-50 disabled:pointer-events-none transition-all duration-150"
              >
                <Send size={14} />
                Submit Changes
              </button>
              <button
                onClick={() => { setEditMode(false); setCustomInput(''); }}
                className="flex items-center gap-1.5 rounded-lg bg-spotify-gray px-4 py-2 text-sm font-medium
                  text-spotify-silver hover:text-spotify-white active:scale-95 transition-all duration-150"
              >
                Cancel
              </button>
            </div>
          </div>
        ) : (
          <div className="flex gap-2 flex-wrap">
            <button
              onClick={handleApprove}
              className="flex items-center gap-1.5 rounded-lg bg-spotify-green px-4 py-2 text-sm font-medium
                text-white hover:brightness-110 active:scale-95 transition-all duration-150"
            >
              <ShieldCheck size={14} />
              Approve
            </button>
            <button
              onClick={handleReject}
              className="flex items-center gap-1.5 rounded-lg bg-spotify-red/80 px-4 py-2 text-sm font-medium
                text-white hover:bg-spotify-red active:scale-95 transition-all duration-150"
            >
              <X size={14} />
              Reject
            </button>
            <button
              onClick={() => setEditMode(true)}
              className="flex items-center gap-1.5 rounded-lg bg-amber-500/80 px-4 py-2 text-sm font-medium
                text-white hover:bg-amber-500 active:scale-95 transition-all duration-150"
            >
              <Pencil size={14} />
              Edit
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="mx-2 my-3 rounded-xl border border-amber-300 bg-amber-50 p-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <input
          type="text"
          value={customInput}
          onChange={(e) => setCustomInput(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && handleCustom()}
          placeholder="Type your response..."
          className="spotify-input flex-1 text-sm py-2"
        />
        <button
          onClick={handleCustom}
          disabled={!customInput.trim()}
          className="shrink-0 flex items-center justify-center gap-1.5 rounded-lg bg-spotify-green px-4 py-2 text-sm
            font-medium text-white hover:brightness-110 active:scale-95
            disabled:opacity-50 disabled:pointer-events-none transition-all duration-150"
        >
          <Send size={14} />
          Send
        </button>
      </div>
    </div>
  );
}
