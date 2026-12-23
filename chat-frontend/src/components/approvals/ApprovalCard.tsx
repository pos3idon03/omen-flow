import { Ban, Clock, CheckCircle, XCircle, Inbox, Eye, Bot, Wrench } from 'lucide-react';
import type { Approval } from '../../types/approval';
import { isToolFailure } from '../../utils/actionReview';
import { recipientOf, senderOf, UNKNOWN_SENDER } from '../../utils/approvalText';
import { closedReason } from '../../utils/closedQuestion';
import { VisibleText } from '../shared/ActionArguments';

const statusConfig = {
  pending: {
    icon: Inbox,
    badge: 'Pending',
    badgeClass: 'bg-spotify-yellow/20 text-spotify-yellow',
    borderClass: 'border-l-spotify-yellow',
  },
  approved: {
    icon: CheckCircle,
    badge: 'Approved',
    badgeClass: 'bg-spotify-green/20 text-spotify-green',
    borderClass: 'border-l-spotify-green',
  },
  rejected: {
    icon: XCircle,
    badge: 'Rejected',
    badgeClass: 'bg-spotify-red/20 text-spotify-red',
    borderClass: 'border-l-spotify-red',
  },
  superseded: {
    icon: Ban,
    badge: 'Closed',
    badgeClass: 'bg-spotify-gray text-spotify-silver',
    borderClass: 'border-l-spotify-line',
  },
} as const;

/** Advice about a failing tool approves and rejects nothing. */
const ANSWERED = { badge: 'Answered', badgeClass: 'bg-spotify-gray text-spotify-silver' };

interface ApprovalCardProps {
  approval: Approval;
  compact?: boolean;
  showActions?: boolean;
  onOpen?: () => void;
  onView?: () => void;
}

export default function ApprovalCard({ approval, compact = false, showActions = false, onOpen, onView }: ApprovalCardProps) {
  const meta = approval.metadata;
  const isAdvice = isToolFailure(meta ?? null);
  const answered = approval.status === 'approved' || approval.status === 'rejected';
  const config = { ...statusConfig[approval.status], ...(isAdvice && answered ? ANSWERED : {}) };
  const Icon = config.icon;
  const sender = senderOf(approval);
  const isAgent = meta?.target_type === 'agent';

  const agentName = (isAgent ? approval.workflow_name : meta?.agent_name || approval.node_name) || 'Agent';
  const tool = meta?.tool_display_name || meta?.tool_name;
  const actionLabel = isAdvice && tool ? `${tool} keeps failing` : tool;

  const date = approval.created_at
    ? new Date(approval.created_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
    : '';

  return (
    <div
      data-approval-card
      className={`bg-spotify-darkgray rounded-lg border-l-4 ${config.borderClass}
        hover:bg-spotify-gray/60 transition-colors ${compact ? 'p-3' : 'p-4'}`}
    >
      <div className="flex items-start gap-3">
        <Icon size={compact ? 16 : 18} className={config.badgeClass.split(' ')[1]} />
        <div className="flex-1 min-w-0">
          {/* Header: agent name + status badge */}
          <div className="flex items-center gap-2 mb-1">
            <span className="flex items-center gap-1.5 text-spotify-white">
              <Bot size={compact ? 12 : 14} className="text-spotify-silver shrink-0" />
              <span className={`font-semibold break-words ${compact ? 'text-xs' : 'text-sm'}`}>
                {agentName}
              </span>
            </span>
            {!compact && (
              <span className={`shrink-0 text-[10px] font-medium px-2 py-0.5 rounded-full ${config.badgeClass}`}>
                {config.badge}
              </span>
            )}
          </div>

          {/* Action label */}
          {!compact && actionLabel && (
            <div className="flex items-center gap-1.5 mb-1.5">
              <Wrench size={11} className="text-spotify-lightgray shrink-0" />
              <span className="text-xs text-spotify-silver">{actionLabel}</span>
            </div>
          )}

          {/* Fallback: show title if no structured metadata */}
          {!compact && !actionLabel && approval.title && (
            <p className="text-xs text-spotify-silver break-words mb-1.5">
              {approval.title}
            </p>
          )}

          {/* Footer: workflow name + date + from whom to whom */}
          <div className="flex items-center gap-3 text-[11px] text-spotify-lightgray">
            {!isAgent && <span className="break-words">{approval.workflow_name}</span>}
            {date && (
              <span className="flex items-center gap-1 shrink-0">
                <Clock size={10} />
                {date}
              </span>
            )}
          </div>
          {!compact && (
            <div className="mt-1 text-[11px] text-spotify-lightgray break-words">
              <p>From: <VisibleText text={sender.name || sender.email || UNKNOWN_SENDER} /></p>
              <p>To: <VisibleText text={recipientOf(approval)} /></p>
            </div>
          )}
          {approval.status === 'superseded' && (
            <p className="mt-1 text-xs text-spotify-silver break-words">{closedReason(approval)}</p>
          )}

          {/* Action buttons */}
          {showActions && approval.status === 'pending' && onOpen ? (
            <div className="flex items-center mt-3">
              <button
                onClick={onOpen}
                aria-label={`Open ${approval.title}`}
                className="flex items-center gap-1 px-3 py-1.5 rounded-md text-xs font-medium
                  bg-spotify-white/10 text-spotify-white hover:bg-spotify-white/20
                  transition-colors"
              >
                <Eye size={13} />
                Open
              </button>
            </div>
          ) : onView ? (
            <div className="flex items-center mt-3">
              <button
                onClick={onView}
                aria-label={`View ${approval.title}`}
                className="flex items-center gap-1 px-3 py-1.5 rounded-md text-xs font-medium
                  bg-spotify-white/10 text-spotify-white hover:bg-spotify-white/20
                  transition-colors"
              >
                <Eye size={13} />
                View
              </button>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
