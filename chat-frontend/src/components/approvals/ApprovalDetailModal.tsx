import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Bot, Clock, MessageSquare, Paperclip, Users, Workflow } from 'lucide-react';
import type { Approval, ApprovalDecision, OriginalInput } from '../../types/approval';
import { useApprovalStore } from '../../stores/approvalStore';
import { useChatStore } from '../../stores/chatStore';
import { whoAnswers } from '../../utils/approvalOfRun';
import { closedReason } from '../../utils/closedQuestion';
import { VisibleText } from '../shared/ActionArguments';
import ActionReview from '../shared/ActionReview';
import MarkdownContent from '../shared/MarkdownContent';
import Modal from '../shared/Modal';

const FACT = 'flex min-w-0 items-center gap-1.5 rounded-md bg-spotify-gray/50 px-2.5 py-1 text-xs text-spotify-silver';

interface ApprovalDetailModalProps {
  approval: Approval | null;
  open: boolean;
  onClose: () => void;
  readOnly?: boolean;
}

export default function ApprovalDetailModal({ approval, open, onClose, readOnly = false }: ApprovalDetailModalProps) {
  if (!approval || !open) return null;
  return (
    <Modal open onClose={onClose} title={approval.title} wide>
      <ApprovalDetail key={approval.id} approval={approval} onClose={onClose} readOnly={readOnly} />
    </Modal>
  );
}

/** What became of it. Somebody else can answer or close it while the dialog is open. */
function outcomeOf(approval: Approval): string {
  if (approval.status === 'pending') return '';
  return approval.status === 'superseded' ? closedReason(approval) : `This was ${approval.status}.`;
}

function ApprovalDetail({ approval, onClose, readOnly }: { approval: Approval; onClose: () => void; readOnly: boolean }) {
  const resolveApproval = useApprovalStore((s) => s.resolveApproval);
  const fetchApprovals = useApprovalStore((s) => s.fetchApprovals);
  const subscribeToApprovalRun = useChatStore((s) => s.subscribeToApprovalRun);
  const navigate = useNavigate();
  const [error, setError] = useState('');

  const { metadata } = approval;
  const canAnswer = !readOnly && approval.status === 'pending';
  const isAgent = metadata?.target_type === 'agent';
  const agentName = isAgent ? approval.workflow_name : metadata?.agent_name || approval.node_name;
  const date = approval.created_at
    ? new Date(approval.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    : '';

  const answer = async (decision: ApprovalDecision, feedback?: string) => {
    setError('');
    try {
      const resolved = await resolveApproval(approval.id, decision, feedback);
      onClose();
      const convId = resolved.run_id
        && subscribeToApprovalRun(resolved.run_id, approval.thread_id, approval.workflow_id);
      if (convId) navigate(`/threads/${convId}`);
    } catch (err) {
      setError((err as Error).message || 'The answer could not be sent.');
      // Somebody else may have answered, or the question was closed.
      void fetchApprovals();
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {agentName && <span className={FACT}><Bot size={12} className="shrink-0" aria-hidden /><span className="sr-only">Agent: </span>{agentName}</span>}
        {!isAgent && <span className={FACT}><Workflow size={12} className="shrink-0" aria-hidden /><span className="sr-only">Workflow: </span>{approval.workflow_name}</span>}
        {approval.operational_role_name && (
          <span className={FACT}><Users size={12} className="shrink-0" aria-hidden /><span className="sr-only">Reviewer: </span>{approval.operational_role_name}</span>
        )}
        {date && <span className={FACT}><Clock size={12} className="shrink-0" aria-hidden />{date}</span>}
      </div>

      {/* Always there, so that a change is read out while the dialog is open. */}
      <p role="status" className="text-sm text-spotify-white empty:sr-only">{outcomeOf(approval)}</p>

      {metadata?.original_input && <OriginalInputSection input={metadata.original_input} />}

      <ActionReview
        metadata={metadata ?? null}
        fallback={<Description approval={approval} />}
        onAnswer={canAnswer ? answer : undefined}
      />

      {readOnly && approval.status === 'pending' && (
        <p className="text-sm text-spotify-white">{whoAnswers(approval)}</p>
      )}

      {error && <p role="alert" className="text-sm text-spotify-red break-words">{error}</p>}
    </div>
  );
}

/** The text about a request, for what `ActionReview` does not show in its own way. */
function Description({ approval }: { approval: Approval }) {
  const { metadata } = approval;
  // The server puts the warning before the description too, and it has a place of its own here.
  const before = metadata?.note ? `${metadata.note}\n\n` : '';
  const text = before && approval.description.startsWith(before)
    ? approval.description.slice(before.length)
    : approval.description;
  if (!text) return <p className="text-sm text-spotify-silver">No description.</p>;
  if (metadata?.action_type === 'guard') {
    return <p className="whitespace-pre-wrap break-words text-sm text-spotify-white"><VisibleText text={text} /></p>;
  }
  return (
    <div className="max-h-[50vh] overflow-y-auto rounded-lg border border-spotify-gray p-3 text-sm text-spotify-white">
      <MarkdownContent untrusted text={text} />
    </div>
  );
}

function OriginalInputSection({ input }: { input: OriginalInput }) {
  const attachments = input.attachments ?? [];
  if (!input.query && attachments.length === 0) return null;
  return (
    <div className="space-y-2">
      <p className="flex items-center gap-2 text-xs font-medium text-spotify-silver">
        <MessageSquare size={14} aria-hidden /> User Request
      </p>
      <div className="space-y-3 rounded-lg border border-spotify-gray p-3">
        {input.query && (
          <p className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words text-sm text-spotify-white">
            <VisibleText text={input.query} />
          </p>
        )}
        {attachments.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {attachments.map((att, i) => (
              <span key={i} className={FACT}>
                <Paperclip size={12} className="shrink-0" aria-hidden />
                <span className="break-all">{att.name || att.type || 'Attachment'}</span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
