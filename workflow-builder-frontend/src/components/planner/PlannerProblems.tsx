/** Why nothing that works came of it, and how to go on. */
export default function PlannerProblems({ problems }: { problems: string[] }) {
  return (
    <div className="mt-2 border-t border-line pt-2 text-sm text-ink">
      {problems.length > 0 && (
        <>
          <p className="font-medium">What did not work:</p>
          <ul className="mb-2 mt-1 list-disc space-y-1 pl-4 marker:text-ink-subtle">
            {problems.map((problem, index) => <li key={index} className="break-words">{problem}</li>)}
          </ul>
        </>
      )}
      <p className="text-ink-muted">Describe it differently, for example with fewer steps, or say which tool to use.</p>
    </div>
  );
}
