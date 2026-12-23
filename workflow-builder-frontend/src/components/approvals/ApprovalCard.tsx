import { Ban, Bot, CheckCircle, Clock, Eye, Inbox, Wrench, XCircle } from 'lucide-react';
import { isToolFailure } from '../../utils/actionReview';
import { recipientOf, senderOf, UNKNOWN_SENDER } from '../../utils/approvalText';
import { closedReason } from '../../utils/closedQuestion';
import type { Approval } from '../../types/approval';
import { VisibleText } from '../shared/ActionArguments';

const STATUS = {
  pending: {
    icon: Inbox, badge: 'Pending', color: 'text-spotify-yellow', fill: 'bg-spotify-yellow/20', border: 'border-l-spotify-yellow',
  },
  approved: {
    icon: CheckCircle, badge: 'Approved', color: 'text-spotify-green', fill: 'bg-spotify-green/20', border: 'border-l-spotify-green',
  },
  rejected: {
    icon: XCircle, badge: 'Rejected', color: 'text-spotify-red', fill: 'bg-spotify-red/20', border: 'border-l-spotify-red',
  },
  superseded: {
    icon: Ban, badge: 'Closed', color: 'text-spotify-silver', fill: 'bg-spotify-gray', border: 'border-l-spotify-line',
  },
} as const;

/** Advice about a failing tool approves and rejects nothing. */
const ANSWERED = { badge: 'Answered', color: 'text-spotify-silver', fill: 'bg-spotify-gray' };

interface ApprovalCardProps {
  approval: Approval;
  /** The person here decides, so the button says Open and not View. */
  canAnswer: boolean;
  onOpen: () => void;
}

export default function ApprovalCard({ approval, canAnswer, onOpen }: ApprovalCardProps) {
  const { metadata } = approval;
  const isAdvice = isToolFailure(metadata);
  const isAnswered = approval.status === 'approved' || approval.status === 'rejected';
  const { icon: Icon, badge, color, fill, border } = {
    ...STATUS[approval.status], ...(isAdvice && isAnswered ? ANSWERED : {}),
  };
  const sender = senderOf(approval);
  const isAgent = metadata?.target_type === 'agent';
  const agentName = (isAgent ? approval.workflow_name : metadata?.agent_name || approval.node_name) || 'Agent';
  const tool = metadata?.tool_display_name || metadata?.tool_name;
  const at = approval.resolved_at ?? approval.created_at;

  return (
    <li
      data-approval-card
      className={`flex items-start gap-3 rounded-lg border-l-4 ${border} bg-spotify-darkgray p-4 transition-colors hover:bg-spotify-gray/60`}
    >
      <Icon size={18} className={`shrink-0 ${color}`} aria-hidden />
      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-center gap-2">
          <Bot size={14} className="shrink-0 text-spotify-silver" aria-hidden />
          <h3 className="min-w-0 break-words text-sm font-semibold text-spotify-white">{agentName}</h3>
          <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${fill} ${color}`}>{badge}</span>
        </div>

        {tool ? (
          <p className="mb-1.5 flex items-center gap-1.5 text-xs text-spotify-silver">
            <Wrench size={11} className="shrink-0 text-spotify-lightgray" aria-hidden />
            <span className="min-w-0 break-words">{isAdvice ? `${tool} keeps failing` : tool}</span>
          </p>
        ) : (
          <p className="mb-1.5 break-words text-xs text-spotify-silver">{approval.title}</p>
        )}

        <div className="flex items-center gap-3 text-[11px] text-spotify-lightgray">
          {!isAgent && <span className="min-w-0 break-words">{approval.workflow_name}</span>}
          {at && (
            <span className="flex shrink-0 items-center gap-1">
              <Clock size={10} aria-hidden />
              {new Date(at).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}
            </span>
          )}
        </div>
        <div className="mt-1 break-words text-[11px] text-spotify-lightgray">
          <p>From: <VisibleText text={sender.name || sender.email || UNKNOWN_SENDER} /></p>
          <p>To: <VisibleText text={recipientOf(approval)} /></p>
        </div>
        {approval.status === 'superseded' && (
          <p className="mt-1 break-words text-xs text-spotify-silver">{closedReason(approval)}</p>
        )}

        <button
          type="button"
          onClick={onOpen}
          aria-label={`${canAnswer ? 'Open' : 'View'} ${approval.title}`}
          className="mt-3 flex items-center gap-1 rounded-md bg-spotify-white/10 px-3 py-1.5 text-xs font-medium text-spotify-white transition-colors hover:bg-spotify-white/20 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
        >
          <Eye size={13} aria-hidden />
          {canAnswer ? 'Open' : 'View'}
        </button>
      </div>
    </li>
  );
}
