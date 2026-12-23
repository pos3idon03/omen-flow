import { Background, BackgroundVariant, Controls } from '@xyflow/react';

/** The dots behind a workflow and the buttons for its size. */
export default function CanvasTools({ readOnly = false }: { readOnly?: boolean }) {
  return (
    <>
      <Background
        variant={BackgroundVariant.Dots}
        gap={20}
        size={1}
        color="rgb(var(--line-strong) / 0.5)"
      />
      <Controls
        showInteractive={!readOnly}
        className="!bg-surface !border-line !rounded-lg !shadow-float
          [&>button]:!bg-surface [&>button]:!border-line
          [&>button]:!text-ink-muted [&>button:hover]:!bg-surface-sunken"
      />
    </>
  );
}
