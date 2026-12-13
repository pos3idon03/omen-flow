import { Fragment, memo, useState } from 'react';
import { visibleParts } from '../../utils/visibleText';

const PREVIEW_LENGTH = 200;
/** A value above one of these gets a box that scrolls, so that the buttons below stay near. */
const LONG_LENGTH = 2000;
const LONG_LINES = 30;
/** With more pieces than this the marks have no colour: each one is an element, and the page would get slow. */
const MAX_PIECES = 1000;
/** What the server puts after a value that it cut. */
const CUT_BY_SERVER = /\n… \(shortened\)$/;

/** Text from outside as it is: no Markdown, and nothing in it is invisible. */
export function VisibleText({ text }: { text: string }) {
  const parts = visibleParts(text);
  if (parts.length > MAX_PIECES) return <>{parts.map((part) => part.text).join('')}</>;
  return (
    <>
      {parts.map((part, i) =>
        part.mark ? (
          <span
            key={i}
            title="A character that cannot be seen"
            className="rounded border border-spotify-red/40 bg-spotify-red/10 px-0.5 font-mono text-spotify-white"
          >
            {part.text}
          </span>
        ) : (
          <Fragment key={i}>{part.text}</Fragment>
        ),
      )}
    </>
  );
}

function LongValue({ name, value, count }: { name: string; value: string; count: number }) {
  return (
    <>
      <p className="font-sans text-xs text-spotify-silver">{count} characters. Scroll to read all of it.</p>
      <div
        role="region"
        aria-label={`${name}, ${count} characters`}
        tabIndex={0}
        className="mt-1 max-h-96 overflow-y-auto rounded border border-spotify-gray p-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
      >
        <VisibleText text={value} />
      </div>
    </>
  );
}

interface ArgumentProps {
  name: string;
  value: string;
  preview: boolean;
}

/** Kept as it is while nothing in it changes: the page loads its list again all the time. */
const Argument = memo(function Argument({ name, value, preview }: ArgumentProps) {
  const [open, setOpen] = useState(false);
  const letters = Array.from(value);
  const cut = preview && letters.length > PREVIEW_LENGTH;
  const shown = cut && !open ? letters.slice(0, PREVIEW_LENGTH).join('') : value;
  const long = shown.length > LONG_LENGTH || shown.split('\n').length > LONG_LINES;

  let content = <VisibleText text={shown} />;
  if (!value) content = <span className="italic text-spotify-silver">empty</span>;
  else if (long) content = <LongValue name={name} value={shown} count={letters.length} />;

  return (
    <div>
      <dt className="text-xs font-medium text-spotify-silver break-words"><VisibleText text={name} />:</dt>
      <dd className="whitespace-pre-wrap break-words font-mono text-xs text-spotify-white">
        {content}
      </dd>
      {cut && (
        <dd className="mt-1 text-xs text-spotify-silver">
          {!open && `Shortened: ${PREVIEW_LENGTH} of ${letters.length} characters. `}
          <button
            type="button"
            aria-expanded={open}
            aria-label={open ? `Show less of ${name}` : `Show all of ${name}`}
            onClick={() => setOpen((v) => !v)}
            className="font-medium text-spotify-green hover:underline"
          >
            {open ? 'Show less' : 'Show all'}
          </button>
        </dd>
      )}
      {CUT_BY_SERVER.test(value) && (!cut || open) && (
        <dd className="mt-1 text-xs text-spotify-red">This value is longer. The rest cannot be shown here.</dd>
      )}
    </div>
  );
});

interface ActionArgumentsProps {
  args: Record<string, string>;
  /** Cuts long values, says so, and opens them on request. Leave it out where somebody decides. */
  preview?: boolean;
}

/** The arguments of an action that waits for an answer, exactly as they will be used. */
export default function ActionArguments({ args, preview = false }: ActionArgumentsProps) {
  const entries = Object.entries(args);
  if (entries.length === 0) return <p className="text-xs text-spotify-silver">No arguments.</p>;
  return (
    <dl className="space-y-2 rounded-lg border border-spotify-gray bg-spotify-black p-3">
      {entries.map(([name, value]) => (
        <Argument key={name} name={name} value={String(value)} preview={preview} />
      ))}
    </dl>
  );
}
