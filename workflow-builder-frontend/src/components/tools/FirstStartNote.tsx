import type { ToolResponse } from '../../types/tool';

/** Says why a tool that runs a command can take long. Always there, so that a screen reader says it when the text comes. */
export default function FirstStartNote({ tool, waiting }: { tool: ToolResponse | null; waiting: boolean }) {
  return (
    <p role="status" className="text-sm text-spotify-silver empty:hidden">
      {waiting && tool?.transport === 'stdio'
        && 'The first start can take up to two minutes, while the package downloads. Keep this window open.'}
    </p>
  );
}
