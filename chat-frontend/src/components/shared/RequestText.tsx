import { useMemo, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import type { ApprovalMetadata } from '../../types/approval';
import { isAboutTool } from '../../utils/actionReview';
import { mayLeaveOut } from '../../utils/untrustedMarkdown';
import { VisibleText } from './ActionArguments';
import MarkdownContent from './MarkdownContent';

function PlainText({ text }: { text: string }) {
  return (
    <p className="whitespace-pre-wrap break-words text-sm text-spotify-white">
      <VisibleText text={text.replace(/\r\n/g, '\n')} />
    </p>
  );
}

/** Like a reply in the chat. What Markdown leaves out can be read as plain text. */
function FormattedText({ text }: { text: string }) {
  const [isPlain, setIsPlain] = useState(false);
  const isPartial = useMemo(() => mayLeaveOut(text), [text]);
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center justify-end gap-x-3">
        {isPartial && !isPlain && (
          <p className="flex min-w-0 items-center gap-1.5 text-xs font-medium text-spotify-white">
            <AlertTriangle size={14} className="shrink-0 text-amber-600" aria-hidden />
            This view may leave out some of the text.
          </p>
        )}
        <button
          type="button"
          onClick={() => setIsPlain((v) => !v)}
          className="rounded text-xs font-medium text-spotify-green hover:underline [@media(pointer:coarse)]:min-h-[44px] focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
        >
          {isPlain ? 'Show formatted' : 'Show as plain text'}
        </button>
      </div>
      <div
        role="region"
        aria-label="Request"
        tabIndex={0}
        className="max-h-[50vh] overflow-y-auto rounded-lg border border-spotify-gray bg-spotify-black p-3 text-sm text-spotify-white focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
      >
        {isPlain ? <PlainText text={text} /> : <MarkdownContent untrusted text={text} />}
      </div>
    </div>
  );
}

interface RequestTextProps {
  text: string;
  /** Says whether it is about a tool, so it is never left out. */
  metadata: ApprovalMetadata | null | undefined;
}

/** What somebody is asked. It can come from anywhere. About a tool it is shown as it is, never as Markdown. */
export default function RequestText({ text, metadata }: RequestTextProps) {
  if (!text) return null;
  return isAboutTool(metadata) ? <PlainText text={text} /> : <FormattedText text={text} />;
}
