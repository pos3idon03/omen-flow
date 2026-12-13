import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Modal from '../components/shared/Modal';

function Page({ onClose = () => {}, escapeCloses }: { onClose?: () => void; escapeCloses?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <Modal open={open} onClose={() => { onClose(); setOpen(false); }} title="Settings" escapeCloses={escapeCloses}>
        <input aria-label="First" />
        <button>Last</button>
      </Modal>
    </>
  );
}

describe('a dialog holds the keyboard', () => {
  it('Tab and Shift+Tab go round inside it', async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    const dialog = screen.getByRole('dialog');
    expect(dialog).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
    await user.tab();
    expect(screen.getByLabelText('First')).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus();
    await user.tab();
    expect(screen.getByRole('button', { name: 'Close' })).toHaveFocus();
    await user.tab({ shift: true });
    expect(screen.getByRole('button', { name: 'Last' })).toHaveFocus();
  });

  it('Escape closes it and the focus goes back to what opened it', async () => {
    const user = userEvent.setup();
    render(<Page />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });

  it('the focus goes back to what opened it also when a field inside took the focus on opening', async () => {
    const user = userEvent.setup();
    function WithField() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>Open</button>
          <Modal open={open} onClose={() => setOpen(false)} title="Rename"><input aria-label="New name" autoFocus /></Modal>
        </>
      );
    }
    render(<WithField />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    expect(screen.getByLabelText('New name')).toHaveFocus();
    await user.keyboard('{Escape}');
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });

  it('Escape does not close it where closing would lose what was typed', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Page onClose={onClose} escapeCloses={false} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{Escape}');
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('only the dialog on top answers Escape', async () => {
    const user = userEvent.setup();
    const outer = vi.fn();
    const inner = vi.fn();
    function Both() {
      const [second, setSecond] = useState(false);
      return (
        <Modal open onClose={outer} title="Outer">
          <button onClick={() => setSecond(true)}>More</button>
          <Modal open={second} onClose={inner} title="Inner"><button>Inside</button></Modal>
        </Modal>
      );
    }
    render(<Both />);
    await user.click(screen.getByRole('button', { name: 'More' }));
    await user.keyboard('{Escape}');
    expect(inner).toHaveBeenCalledTimes(1);
    expect(outer).not.toHaveBeenCalled();
  });
});
