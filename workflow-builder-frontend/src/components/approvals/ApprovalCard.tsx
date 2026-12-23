import { Ban, Bot, CheckCircle, Clock, Eye, Inbox, Wrench, XCircle } from 'lucide-react';
import { isToolFailure } from '../../utils/actionReview';
import { deadlineOf, recipientOf, senderOf, UNKNOWN_SENDER } from '../../utils/approvalText';
import { closedReason, isExpired } from '../../utils/closedQuestion';
import type { Approval, ApprovalStatus } from '../../types/approval';
import { VisibleText } from '../shared/ActionArguments';

const STATUS = {
  pending: {
    icon: Inbox, badge: 'Pending', color: 'text-warning', fill: 'bg-warning-soft',
  },
  approved: {
    icon: CheckCircle, badge: 'Approved', color: 'text-success', fill: 'bg-success-soft',
  },
  rejected: {
    icon: XCircle, badge: 'Rejected', color: 'text-danger', fill: 'bg-danger-soft',
  },
  expired: {
    icon: Ban, badge: 'Expired', color: 'text-ink-muted', fill: 'bg-surface-sunken',
  },
} as const;

/** Advice about a failing tool approves and rejects nothing. */
const ANSWERED = { badge: 'Answered', color: 'text-ink-muted', fill: 'bg-surface-sunken' };

interface ApprovalCardProps {
  approval: Approval;
  /** The person here decides, so the button says Open and not View. */
  canAnswer: boolean;
  onOpen: () => void;
}

export default function ApprovalCard({ approval, canAnswer, onOpen }: ApprovalCardProps) {
  const { metadata } = approval;
  const isAdvice = isToolFailure(metadata);
  const state = isExpired(approval) ? 'expired' : (approval.status as Exclude<ApprovalStatus, 'superseded'>);
  const isAnswered = state === 'approved' || state === 'rejected';
  const { icon: Icon, badge, color, fill } = {
    ...STATUS[state], ...(isAdvice && isAnswered ? ANSWERED : {}),
  };
  const sender = senderOf(approval);
  const deadline = deadlineOf(approval);
  const isAgent = metadata?.target_type === 'agent';
  const agentName = (isAgent ? approval.workflow_name : metadata?.agent_name || approval.node_name) || 'Agent';
  const tool = metadata?.tool_display_name || metadata?.tool_name;
  const at = approval.resolved_at ?? approval.created_at;

  return (
    <li
      data-approval-card
      className={`flex items-start gap-3 card p-4`}
    >
      <Icon size={18} className={`shrink-0 ${color}`} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-center gap-2">
          <Bot size={14} className="shrink-0 text-ink-muted" aria-hidden />
          <h3 className="min-w-0 break-words text-sm font-semibold text-ink">{agentName}</h3>
          <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${fill} ${color}`}>{badge}</span>
        </div>

        {tool ? (
          <p className="mb-1.5 flex items-center gap-1.5 text-xs text-ink-muted">
            <Wrench size={11} className="shrink-0 text-ink-subtle" aria-hidden />
            <span className="min-w-0 break-words">{isAdvice ? `${tool} keeps failing` : tool}</span>
          </p>
        ) : (
          <p className="mb-1.5 break-words text-xs text-ink-muted">{approval.title}</p>
        )}

        <div className="flex items-center gap-3 text-xs text-ink-subtle">
          {!isAgent && <span className="min-w-0 break-words">{approval.workflow_name}</span>}
          {at && (
            <span className="flex shrink-0 items-center gap-1">
              <Clock size={10} aria-hidden />
              {new Date(at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}
            </span>
          )}
        </div>
        <div className="mt-1 break-words text-xs text-ink-subtle">
          <p>From: <VisibleText text={sender.name || sender.email || UNKNOWN_SENDER} /></p>
          <p>To: <VisibleText text={recipientOf(approval)} /></p>
        </div>
        {state === 'expired' && (
          <p className="mt-1 break-words text-xs text-ink-muted">{closedReason(approval)}</p>
        )}
        {deadline && <p className="mt-1 text-xs text-ink-muted">{deadline}</p>}

        <button
          type="button"
          onClick={onOpen}
          aria-label={`${canAnswer ? 'Open' : 'View'} ${approval.title}`}
          className="btn btn-secondary btn-sm mt-3"
        >
          <Eye size={13} aria-hidden />
          {canAnswer ? 'Open' : 'View'}
        </button>
      </div>
    </li>
  );
}
