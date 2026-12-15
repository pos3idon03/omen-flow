import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import ChatInput from '../ChatInput';

const sendMessage = vi.fn();
vi.mock('../../../stores/chatStore', () => ({
  useChatStore: (sel: (s: Record<string, unknown>) => unknown) =>
    sel({ running: false, sendMessage, stopExecution: vi.fn(), stopping: new Set() }),
}));
const upload = vi.fn();
vi.mock('../../../api/chat', () => ({ uploadAttachment: (file: File) => upload(file) }));

const REFUSAL = 'Unsupported file type. Accepted: PDF, Word, text.';
const refused = () => Object.assign(new Error(REFUSAL), { status: 400 });
const taken = (file: File) => ({ attachment: { original_name: file.name, storage_path: file.name } });

const attach = (...names: string[]) => userEvent.upload(
  document.querySelector<HTMLInputElement>('input[type=file]')!, names.map((name) => new File(['x'], name)), { applyAccept: false },
);
const box = () => screen.getByRole('textbox', { name: 'Message' });
const send = () => screen.getByRole('button', { name: 'Send' });
const filesSent = () => sendMessage.mock.calls.map((c) => c[2].preUploadedAttachments?.map((a: { original_name: string }) => a.original_name));

beforeEach(() => {
  vi.clearAllMocks();
  upload.mockImplementation(async (file: File) => {
    if (file.name.endsWith('.exe')) throw refused();
    return taken(file);
  });
});

describe('a file that the server refuses', () => {
  it('says which file was not attached, and why', async () => {
    render(<ChatInput />);
    await attach('virus.exe');
    expect(await screen.findByRole('alert')).toHaveTextContent(`virus.exe was not attached. ${REFUSAL}`);
    expect(screen.queryByRole('button', { name: /try again/i })).not.toBeInTheDocument();
  });

  it('holds the message back, with the reason, until it is removed', async () => {
    render(<ChatInput />);
    await attach('virus.exe', 'report.pdf');
    await userEvent.type(box(), 'Read both{Enter}');
    expect(sendMessage).not.toHaveBeenCalled();
    expect(send()).toBeDisabled();
    expect(send()).toHaveAccessibleDescription(/remove the file that was not attached/i);
    expect(box()).toHaveAccessibleDescription(/remove the file that was not attached/i);
    expect(box()).toHaveValue('Read both');

    await userEvent.click(screen.getByRole('button', { name: 'Remove virus.exe' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(box()).not.toHaveAccessibleDescription();
    await userEvent.click(send());
    expect(filesSent()).toEqual([['report.pdf']]);
  });
});

it('a file that did not get through can be tried again', async () => {
  upload.mockRejectedValueOnce(new Error('Network Error'));
  render(<ChatInput />);
  await attach('report.pdf');
  expect(await screen.findByRole('alert')).toHaveTextContent('report.pdf was not attached. Network Error');

  let finish!: () => void;
  upload.mockImplementationOnce((file: File) => new Promise((resolve) => { finish = () => resolve(taken(file)); }));
  await userEvent.click(screen.getByRole('button', { name: 'Try again: report.pdf' }));
  expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  expect(send()).toBeDisabled();
  await act(async () => finish());
  await userEvent.type(box(), 'Read it{Enter}');
  expect(filesSent()).toEqual([['report.pdf']]);
});
