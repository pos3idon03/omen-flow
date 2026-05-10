import { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { CheckCircle, XCircle, Pencil, Clock, Send, Bot, Wrench, MessageSquare, Paperclip } from 'lucide-react';
import type { Approval, OriginalInput } from '../../types/approval';
import { useApprovalStore } from '../../stores/approvalStore';
import { useChatStore, setChatNavigate, clearChatNavigate } from '../../stores/chatStore';
import ApprovalContentPreview from './ApprovalContentPreview';
import MarkdownContent from '../shared/MarkdownContent';
import Modal from '../shared/Modal';

interface ApprovalDetailModalProps {
  approval: Approval | null;
  open: boolean;
  onClose: () => void;
  readOnly?: boolean;
}

export default function ApprovalDetailModal({ approval, open, onClose, readOnly = false }: ApprovalDetailModalProps) {
  const resolveApproval = useApprovalStore((s) => s.resolveApproval);
  const subscribeToApprovalRun = useChatStore((s) => s.subscribeToApprovalRun);
  const navigate = useNavigate();
  const [resolving, setResolving] = useState<string | null>(null);
  const [showFeedback, setShowFeedback] = useState(false);
  const [feedback, setFeedback] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setChatNavigate(navigate);
    return () => clearChatNavigate();
  }, [navigate]);

  if (!approval) return null;

  const meta = approval.metadata;
  const agentName = meta?.agent_name || approval.node_name || 'Agent';
  const actionLabel = meta?.tool_display_name || null;
  const contentPreview = meta?.content_preview || null;
  const originalInput = meta?.original_input || null;

  const date = approval.created_at
    ? new Date(approval.created_at).toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      })
    : '';

  const handleResolve = async (decision: 'approved' | 'rejected', feedbackText?: string) => {
    setResolving(decision);
    setError(null);
    try {
      const resolved = await resolveApproval(approval.id, decision, feedbackText);
      if (resolved.run_id) {
        subscribeToApprovalRun(resolved.run_id, approval.thread_id, approval.workflow_id);
      }
      resetAndClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit approval decision');
    } finally {
      setResolving(null);
    }
  };

  const handleFeedbackSubmit = () => {
    if (!feedback.trim()) return;
    handleResolve('rejected', feedback.trim());
  };

  const resetAndClose = () => {
    setShowFeedback(false);
    setFeedback('');
    setError(null);
    onClose();
  };

  return (
    <Modal open={open} onClose={resetAndClose} title={approval.title} wide>
      <div className="space-y-4">
        {/* Agent identity + action header */}
        <div className="flex flex-wrap items-center gap-3">
          <span className="flex items-center gap-1.5 bg-spotify-gray/50 px-2.5 py-1 rounded-md text-xs text-spotify-white">
            <Bot size={12} />
            {agentName}
          </span>
          {actionLabel && (
            <span className="flex items-center gap-1.5 bg-spotify-gray/50 px-2.5 py-1 rounded-md text-xs text-spotify-silver">
              <Wrench size={11} />
              {actionLabel}
            </span>
          )}
          <span className="bg-spotify-gray/50 px-2.5 py-1 rounded-md text-xs text-spotify-lightgray">
            {approval.workflow_name}
          </span>
          {approval.operational_role_name && (
            <span className="bg-spotify-gray/50 px-2.5 py-1 rounded-md text-xs text-spotify-lightgray">
              {approval.operational_role_name}
            </span>
          )}
          {date && (
            <span className="flex items-center gap-1 text-xs text-spotify-lightgray">
              <Clock size={12} />
              {date}
            </span>
          )}
        </div>

        {originalInput && (originalInput.query || (originalInput.attachments && originalInput.attachments.length > 0)) && (
          <OriginalInputSection input={originalInput} />
        )}

        {/* Content preview: structured if metadata present, raw markdown fallback */}
        {contentPreview && contentPreview.type !== 'review' ? (
          <ApprovalContentPreview preview={contentPreview} description={approval.description} />
        ) : (
          <div className="bg-spotify-black/30 rounded-lg p-4 text-sm text-spotify-silver leading-relaxed max-h-[50vh] overflow-y-auto">
            <MarkdownContent text={approval.description || 'No description provided.'} />
          </div>
        )}

        {!readOnly && (
          <>
            {showFeedback && (
              <div className="space-y-2">
                <label htmlFor="approval-feedback" className="text-xs font-medium text-spotify-silver">
                  Feedback
                </label>
                <textarea
                  id="approval-feedback"
                  value={feedback}
                  onChange={(e) => {
                    setFeedback(e.target.value);
                    if (error) setError(null);
                  }}
                  placeholder="Explain what needs to be changed..."
                  className="w-full rounded-lg bg-spotify-black/40 border border-spotify-gray px-3 py-2
                    text-sm text-spotify-white placeholder:text-spotify-lightgray
                    focus:outline-none focus:border-spotify-yellow/60 resize-none"
                  rows={3}
                />
              </div>
            )}

            {error && <p className="text-xs text-spotify-red">{error}</p>}

            <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-spotify-gray">
              <button
                onClick={() => handleResolve('approved')}
                disabled={resolving !== null}
                className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium
                  bg-spotify-green/20 text-spotify-green hover:bg-spotify-green/30
                  disabled:opacity-50 transition-colors flex-1 sm:flex-initial"
              >
                <CheckCircle size={15} />
                {resolving === 'approved' ? 'Approving...' : 'Approve'}
              </button>
              <button
                onClick={() => handleResolve('rejected')}
                disabled={resolving !== null}
                className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium
                  bg-spotify-red/20 text-spotify-red hover:bg-spotify-red/30
                  disabled:opacity-50 transition-colors flex-1 sm:flex-initial"
              >
                <XCircle size={15} />
                {resolving === 'rejected' ? 'Rejecting...' : 'Reject'}
              </button>

              {!showFeedback ? (
                <button
                  onClick={() => {
                    setShowFeedback(true);
                    setError(null);
                  }}
                  disabled={resolving !== null}
                  className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium
                    bg-spotify-yellow/20 text-spotify-yellow hover:bg-spotify-yellow/30
                    disabled:opacity-50 transition-colors flex-1 sm:flex-initial"
                >
                  <Pencil size={15} />
                  Edit
                </button>
              ) : (
                <button
                  onClick={handleFeedbackSubmit}
                  disabled={resolving !== null || !feedback.trim()}
                  className="flex items-center justify-center gap-1.5 px-4 py-2 rounded-lg text-sm font-medium
                    bg-spotify-yellow/20 text-spotify-yellow hover:bg-spotify-yellow/30
                    disabled:opacity-50 transition-colors flex-1 sm:flex-initial"
                >
                  <Send size={15} />
                  {resolving === 'rejected' ? 'Sending...' : 'Send Feedback'}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}

function OriginalInputSection({ input }: { input: OriginalInput }) {
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2 text-xs text-spotify-lightgray">
        <MessageSquare size={14} />
        <span className="font-medium">User Request</span>
      </div>
      <div className="bg-spotify-black/30 rounded-lg p-4 space-y-3">
        {input.query && (
          <p className="text-sm text-spotify-silver leading-relaxed whitespace-pre-wrap">
            {input.query}
          </p>
        )}
        {input.attachments && input.attachments.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-1">
            {input.attachments.map((att, i) => (
              <span
                key={i}
                className="flex items-center gap-1.5 bg-spotify-gray/40 px-2.5 py-1 rounded-md text-[11px] text-spotify-silver"
              >
                <Paperclip size={10} />
                {att.name || att.type || 'Attachment'}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
