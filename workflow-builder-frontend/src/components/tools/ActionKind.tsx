import type { AppAction } from '../../api/connectedApps';

const KINDS: Record<AppAction['kind'], string> = {
  reads: 'Only reads',
  writes: 'Asks first',
  always_asks: 'Always asks first',
};

/** Whether an action of a connected app asks a person before it runs. */
export default function ActionKind({ kind }: { kind: AppAction['kind'] }) {
  return <span className={`shrink-0 text-xs ${kind === 'reads' ? 'text-ink-muted' : 'text-warning'}`}>{KINDS[kind]}</span>;
}
