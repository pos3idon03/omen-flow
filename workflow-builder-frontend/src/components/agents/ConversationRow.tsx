import { Loader2, MessageSquare, Trash2 } from 'lucide-react';

interface ConversationRowProps {
  title: string;
  active: boolean;
  /** A run is at work in it. */
  working?: boolean;
  onSelect: () => void;
  onDelete: () => void;
}

/** A saved conversation in the list beside a chat. */
export default function ConversationRow({ title: saved, active, working, onSelect, onDelete }: ConversationRowProps) {
  const title = saved || 'Untitled';
  return (
    <div
      className={`group flex items-center gap-2 pr-3 mx-2 rounded-md transition-colors text-sm
        ${active
          ? 'bg-spotify-gray text-spotify-white'
          : 'text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray/50'
        }`}
    >
      <button
        type="button"
        aria-current={active ? 'true' : undefined}
        onClick={onSelect}
        className="flex min-w-0 flex-1 items-center gap-2 rounded-md py-2.5 pl-3 text-left"
      >
        {working
          ? <Loader2 size={14} className="shrink-0 animate-spin motion-reduce:animate-none text-spotify-green" aria-hidden />
          : <MessageSquare size={14} className="shrink-0" aria-hidden />}
        <span className="flex-1 truncate">{title}</span>
        {working && <span className="sr-only">(at work)</span>}
      </button>
      <button
        type="button"
        aria-label={`Delete conversation: ${title}`}
        onClick={onDelete}
        className="opacity-0 group-hover:opacity-100 focus-visible:opacity-100 text-spotify-lightgray
          hover:text-spotify-red transition-opacity"
      >
        <Trash2 size={12} aria-hidden />
      </button>
    </div>
  );
}
