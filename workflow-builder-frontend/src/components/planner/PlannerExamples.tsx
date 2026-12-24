interface PlannerExamplesProps {
  about: string;
  examples: string[];
  onChoose: (text: string) => void;
}

/** What stands in an empty chat. An example fills the box and sends nothing. */
export default function PlannerExamples({ about, examples, onChoose }: PlannerExamplesProps) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">{about}</p>
      <p className="text-xs font-medium text-ink-subtle">For example</p>
      {examples.map((text) => (
        <button
          key={text}
          type="button"
          onClick={() => onChoose(text)}
          className="block w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-left text-sm text-ink hover:border-ink-muted hover:bg-surface-sunken"
        >
          {text}
        </button>
      ))}
    </div>
  );
}
