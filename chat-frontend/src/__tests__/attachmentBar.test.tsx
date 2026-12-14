import { expect, it, vi } from 'vitest';
import { render } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import AttachmentBar from '../components/shared/AttachmentBar';

it('offers every kind of document that the server reads, also Word', () => {
  const { container } = render(<AttachmentBar files={[]} onAdd={() => {}} onRemove={() => {}} />);
  const offered = container.querySelector<HTMLInputElement>('input[type=file]')!.accept.split(',');
  expect(offered).toEqual(expect.arrayContaining(['.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt']));
});

it.each([
  ['notes.txt', 'text/plain'], ['readme.md', ''], ['prices.csv', 'application/vnd.ms-excel'], ['page.html', 'text/html'], ['old.htm', ''],
])('takes the text file %s, which the browser calls "%s", and shows it as a document', async (name, type) => {
  const onAdd = vi.fn();
  const file = new File(['x'], name, { type });
  const { container, rerender } = render(<AttachmentBar files={[]} onAdd={onAdd} onRemove={() => {}} />);
  await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, file);
  expect(onAdd).toHaveBeenCalledWith([file]);
  rerender(<AttachmentBar files={[file]} onAdd={onAdd} onRemove={() => {}} />);
  expect(container.querySelector('.lucide-file-text')).toBeInTheDocument();
});

it.each([['renamed', 'text/markdown'], ['server.log', 'text/plain']])('does not offer %s, which the server refuses for its name', async (name, type) => {
  const onAdd = vi.fn();
  const { container } = render(<AttachmentBar files={[]} onAdd={onAdd} onRemove={() => {}} />);
  await userEvent.upload(container.querySelector<HTMLInputElement>('input[type=file]')!, new File(['x'], name, { type }));
  expect(onAdd).not.toHaveBeenCalled();
});
