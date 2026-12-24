import { useMemo, type ReactNode } from 'react';
import { diffOf, shorten, type DiffPart } from '../../utils/textDiff';
import { VisibleText } from '../shared/ActionArguments';

/** Longer than this, only what is around the differences is shown at first. */
const LONG = 400;

/** Whether a text is higher than its box in a narrow panel, in lines of about 50 characters. */
const LINES = 14;
const isHigh = (text: string) => text.split('\n').reduce((sum, line) => sum + Math.ceil(line.length / 50 || 1), 0) > LINES;

interface TextProps {
  label: string;
  isMono: boolean;
  /** What `children` shows, to say how much there is. */
  text?: string | null;
  children: ReactNode;
}

function Text({ label, isMono, text, children }: TextProps) {
  return (
    <div className="mt-2">
      <p className="text-xs font-medium text-ink-subtle">{label}</p>
      {text && isHigh(text) && <p className="text-xs text-ink-muted">{Array.from(text).length} characters. Scroll to read all of it.</p>}
      <div
        role="region"
        aria-label={label}
        tabIndex={0}
        className={`mt-0.5 max-h-72 overflow-auto whitespace-pre-wrap break-words rounded-md bg-surface-sunken px-2.5 py-1.5 ${
          isMono ? 'font-mono text-xs' : 'text-sm'}`}
      >
        {children}
      </div>
    </div>
  );
}

const Parts = ({ parts }: { parts: DiffPart[] }) => (
  <>
    {parts.map(({ kind, text }, index) => {
      if (kind === 'old') return <del key={index} className="rounded-sm bg-danger-soft text-danger"><VisibleText text={text} /></del>;
      if (kind === 'new') return <ins key={index} className="rounded-sm bg-success-soft font-medium text-success underline"><VisibleText text={text} /></ins>;
      return <span key={index}><VisibleText text={text} /></span>;
    })}
  </>
);

const nothing = (text: string) => <span className="text-ink-muted">{text}</span>;

interface ChangedTextProps {
  before: string | null;
  after: string | null;
  /** What to do when nothing takes the place of the old text. */
  emptied: string;
  isMono: boolean;
}

/** The old and the new text of a field, with the words that differ. */
export default function ChangedText({ before, after, emptied, isMono }: ChangedTextProps) {
  const parts = useMemo(() => (before && after ? diffOf(before, after) : null), [before, after]);
  const isLong = Math.max(before?.length ?? 0, after?.length ?? 0) > LONG;

  if (parts && isLong) {
    const shortened = shorten(parts);
    return (
      <>
        <Text label="What differs" isMono={isMono} text={shortened.map(({ text }) => text).join('')}><Parts parts={shortened} /></Text>
        <details className="mt-2">
          <summary className="cursor-pointer rounded-sm text-xs font-medium text-accent-ink hover:underline">Show both texts in full</summary>
          <Text label="Before" isMono={isMono} text={before}><VisibleText text={before!} /></Text>
          <Text label="New" isMono={isMono} text={after}><VisibleText text={after!} /></Text>
        </details>
      </>
    );
  }
  return (
    <>
      <Text label="Before" isMono={isMono} text={before}>
        {parts ? <Parts parts={parts.filter(({ kind }) => kind !== 'new')} /> : before === null ? nothing('Empty') : <VisibleText text={before} />}
      </Text>
      <Text label="New" isMono={isMono} text={after}>
        {parts ? <Parts parts={parts.filter(({ kind }) => kind !== 'old')} /> : after === null ? nothing(emptied) : <VisibleText text={after} />}
      </Text>
    </>
  );
}
