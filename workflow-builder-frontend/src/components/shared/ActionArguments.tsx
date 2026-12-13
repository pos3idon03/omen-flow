import { Fragment, useState } from 'react';
import { visibleParts } from '../../utils/visibleText';

const PREVIEW_LENGTH = 200;
/** What the server puts after a value that it cut. */
const CUT_BY_SERVER = /\n… \(shortened\)$/;

/** Text from outside as it is: no Markdown, and nothing in it is invisible. */
export function VisibleText({ text }: { text: string }) {
  return (
    <>
      {visibleParts(text).map((part, i) =>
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

function Argument({ name, value, preview }: { name: string; value: string; preview: boolean }) {
  const [open, setOpen] = useState(false);
  const letters = Array.from(value);
  const long = preview && letters.length > PREVIEW_LENGTH;
  const shown = long && !open ? letters.slice(0, PREVIEW_LENGTH).join('') : value;

  return (
    <div>
      <dt className="text-xs font-medium text-spotify-silver break-words"><VisibleText text={name} />:</dt>
      <dd className="whitespace-pre-wrap break-words font-mono text-xs text-spotify-white">
        {value ? <VisibleText text={shown} /> : <span className="italic text-spotify-silver">empty</span>}
      </dd>
      {long && (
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
      {CUT_BY_SERVER.test(value) && (!long || open) && (
        <dd className="mt-1 text-xs text-spotify-red">This value is longer. The rest cannot be shown here.</dd>
      )}
    </div>
  );
}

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
