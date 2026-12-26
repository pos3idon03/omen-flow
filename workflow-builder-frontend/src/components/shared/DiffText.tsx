function DiffLine({ line }: { line: string }) {
  let cls = 'text-ink-muted';
  if (line.startsWith('+') && !line.startsWith('+++')) cls = 'text-success bg-success-soft';
  else if (line.startsWith('-') && !line.startsWith('---')) cls = 'text-danger bg-danger-soft';
  else if (line.startsWith('@@')) cls = 'text-info';
  return <div className={`px-3 py-0.5 font-mono text-xs whitespace-pre-wrap ${cls}`}>{line}</div>;
}

/** A unified diff. */
export default function DiffText({ diff }: { diff: string }) {
  return <>{diff.split('\n').map((line, i) => <DiffLine key={i} line={line} />)}</>;
}
