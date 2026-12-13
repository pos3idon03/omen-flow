import { expect, it } from 'vitest';
import { render } from '@testing-library/react';
import AttachmentBar from '../components/shared/AttachmentBar';

it('offers every kind of document that the server reads, also Word', () => {
  const { container } = render(<AttachmentBar files={[]} onAdd={() => {}} onRemove={() => {}} />);
  const offered = container.querySelector<HTMLInputElement>('input[type=file]')!.accept.split(',');
  expect(offered).toEqual(expect.arrayContaining(['.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt']));
});
