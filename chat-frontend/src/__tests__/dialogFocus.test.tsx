import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Modal from '../components/shared/Modal';

function Page({ onClose = () => {}, typed }: { onClose?: () => void; typed?: boolean }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button onClick={() => setOpen(true)}>Open</button>
      <Modal open={open} onClose={() => { onClose(); setOpen(false); }} title="Settings" hasUnsavedInput={typed}>
        <input aria-label="First" />
        <button>Last</button>
      </Modal>
    </>
  );
}

describe('a dialog holds the keyboard', () => {
  afterEach(() => vi.restoreAllMocks());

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

  describe('with something typed that would be lost', () => {
    const open = async (onClose = vi.fn()) => {
      const user = userEvent.setup();
      render(<Page onClose={onClose} typed />);
      await user.click(screen.getByRole('button', { name: 'Open' }));
      return { user, onClose };
    };

    const question = () => screen.findByRole('dialog', { name: 'Close without saving?' });

    it('Escape asks first, and a no keeps the dialog and its focus', async () => {
      const { user, onClose } = await open();
      await user.click(screen.getByLabelText('First'));
      await user.keyboard('{Escape}');
      await question();
      await user.click(screen.getByRole('button', { name: 'Keep editing' }));
      expect(onClose).not.toHaveBeenCalled();
      expect(screen.getAllByRole('dialog')).toHaveLength(1);
      expect(screen.getByLabelText('First')).toHaveFocus();
    });

    it('Escape asks first, and a yes closes it', async () => {
      const { user, onClose } = await open();
      await user.keyboard('{Escape}');
      await question();
      await user.click(screen.getByRole('button', { name: 'Close without saving' }));
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('a second Escape answers the question with no', async () => {
      const { user, onClose } = await open();
      await user.keyboard('{Escape}');
      await question();
      await user.keyboard('{Escape}');
      expect(onClose).not.toHaveBeenCalled();
      expect(screen.getByRole('dialog', { name: 'Settings' })).toBeInTheDocument();
    });

    it('a click outside asks in the same way', async () => {
      const { user, onClose } = await open();
      await user.click(screen.getByRole('dialog').parentElement!);
      await question();
      await user.click(screen.getByRole('button', { name: 'Keep editing' }));
      expect(onClose).not.toHaveBeenCalled();
    });

    it('the Close button closes at once', async () => {
      const { user, onClose } = await open();
      await user.click(screen.getByRole('button', { name: 'Close' }));
      expect(onClose).toHaveBeenCalledTimes(1);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
  });

  it('without anything typed Escape and a click outside close without asking', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(<Page onClose={onClose} />);
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.keyboard('{Escape}');
    await user.click(screen.getByRole('button', { name: 'Open' }));
    await user.click(screen.getByRole('dialog').parentElement!);
    expect(onClose).toHaveBeenCalledTimes(2);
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
