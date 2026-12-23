import { useEffect, useRef } from 'react';
import { createRoot } from 'react-dom/client';
import Button from './Button';
import Modal from './Modal';

export interface Question {
  title: string;
  text?: string;
  /** What the button does, in a word: "Delete". */
  action: string;
  cancel?: string;
  /** Cannot be undone, or takes something away. */
  danger?: boolean;
}

function Ask({ title, text, action, cancel = 'Cancel', danger, answer }: Question & { answer: (yes: boolean) => void }) {
  const stay = useRef<HTMLDivElement>(null);
  // Enter must not delete anything by accident.
  useEffect(() => stay.current?.querySelector('button')?.focus(), []);
  return (
    <Modal open size="small" onClose={() => answer(false)} title={title}>
      {text && <p className="text-sm text-ink-muted">{text}</p>}
      <div ref={stay} className="mt-6 flex flex-wrap justify-end gap-2">
        <Button type="button" variant="secondary" onClick={() => answer(false)}>{cancel}</Button>
        <Button type="button" variant={danger ? 'danger' : 'primary'} onClick={() => answer(true)}>{action}</Button>
      </div>
    </Modal>
  );
}

/** Asks in a dialog of the app what `window.confirm` would ask in one of the browser. True for yes. */
export function askFirst(question: Question): Promise<boolean> {
  return new Promise((resolve) => {
    const place = document.body.appendChild(document.createElement('div'));
    const root = createRoot(place);
    const answer = (yes: boolean) => {
      root.unmount();
      place.remove();
      resolve(yes);
    };
    root.render(<Ask {...question} answer={answer} />);
  });
}
